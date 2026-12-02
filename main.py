"""Catplay Account Manager.

Stores account data (email, cookies, Better Auth token) in accounts/<Name>/.
Login/registration is done manually in a fresh browser window; after the
session cookie appears, the data is saved automatically.
"""

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
ACCOUNTS_DIR = BASE_DIR / "accounts"
DOMEN = os.getenv("CATPLAY_DOMEN", "catplay.org")
HOME_URL = f"https://{DOMEN}/"
CLAIM_URL = f"https://{DOMEN}/api/rewards/claim"
TRANSFER_URL = f"https://{DOMEN}/api/transfer"
TRANSFER_AMOUNT = 10.0
TRANSFER_LIVE = os.getenv("CATPLAY_TRANSFER_LIVE", "0").strip().lower() in (
    "1", "y", "yes", "true", "да",
)
AUTH_COOKIE = "__Secure-better-auth.session_token"
LOGIN_TIMEOUT = int(os.getenv("ACCOUNT_MANAGER_TIMEOUT", "600"))
CLAIM_TIMEOUT = (5, 15)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def load_accounts():
    accounts = []
    if not ACCOUNTS_DIR.exists():
        return accounts
    for folder in sorted(ACCOUNTS_DIR.iterdir()):
        data_file = folder / "account.json"
        if not folder.is_dir() or not data_file.is_file():
            continue
        try:
            data = json.loads(data_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["_folder"] = folder.name
                accounts.append(data)
        except Exception as exc:
            print(f"  ! Не удалось прочитать {data_file.name}: {exc}")
    return accounts


def print_accounts(accounts):
    if not accounts:
        print("  Аккаунтов пока нет.")
        return

    print(f"  {'#':<4}{'Название':<22}{'Почта':<34}{'Обновлено':<22}")
    print("  " + "-" * 82)
    for index, account in enumerate(accounts, start=1):
        name = str(account.get("name", account.get("_folder", "?")))[:21]
        email = str(account.get("email") or "-")[:33]
        updated = str(account.get("updated_at") or "")[:21]
        print(f"  {index:<4}{name:<22}{email:<34}{updated:<22}")


def make_driver(detach=False):
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    from selenium.webdriver.edge.options import Options as EdgeOptions

    errors = []
    attempts = [
        ("Chrome", lambda: ChromeOptions()),
        ("Edge", lambda: EdgeOptions()),
    ]

    for label, options_factory in attempts:
        driver = None
        try:
            options = options_factory()
            options.add_argument("--disable-blink-features=AutomationControlled")
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option("useAutomationExtension", False)
            if detach:
                options.add_experimental_option("detach", True)
            if label == "Chrome":
                driver = webdriver.Chrome(options=options)
            else:
                driver = webdriver.Edge(options=options)

            try:
                driver.execute_cdp_cmd(
                    "Page.addScriptToEvaluateOnNewDocument",
                    {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"},
                )
            except Exception:
                pass
            return driver, label
        except Exception as exc:
            if driver is not None:
                try:
                    driver.quit()
                except Exception:
                    pass
            errors.append(f"{label}: {str(exc)[:160]}")

    raise RuntimeError("Не удалось запустить браузер.\n" + "\n".join(errors))


def ask_keep_browser():
    answer = input("  Оставить браузер открытым после завершения? [Y/n]: ").strip().lower()
    if answer in ("n", "no", "н", "нет"):
        return False
    return answer in ("", "y", "yes", "д", "да")


def wait_for_auth_cookie(driver):
    from selenium.webdriver.support.ui import WebDriverWait

    def logged_in(browser):
        try:
            return any(
                cookie.get("name") == AUTH_COOKIE and cookie.get("value")
                for cookie in browser.get_cookies()
            )
        except Exception:
            return False

    print(f"\n  Открыт браузер: {HOME_URL}")
    print("  Войдите или зарегистрируйтесь. Данные сохранятся автоматически после входа.")
    print(f"  Ожидание до {LOGIN_TIMEOUT} сек. (можно прервать Ctrl+C).\n")

    WebDriverWait(driver, LOGIN_TIMEOUT, poll_frequency=0.5).until(
        logged_in,
        "Вход не обнаружен: cookie better auth не появился вовремя",
    )


def fetch_session(driver):
    script = """
    const done = arguments[arguments.length - 1];
    fetch('/api/auth/get-session', {credentials: 'include'})
      .then(r => r.json())
      .then(data => done(data))
      .catch(() => done(null));
    """
    try:
        return driver.execute_async_script(script)
    except Exception:
        return None


def choose_folder_name(existing=(), allow_existing=False):
    while True:
        name = input("  Название аккаунта: ").strip()
        if not name:
            print("  Название не может быть пустым.")
            continue
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("._") or "account"
        if safe in existing and not allow_existing:
            print("  Такая папка уже есть. Введите другое название.")
            continue
        return name, safe


def save_account(name, folder_name, driver, session, previous=None):
    cookies = driver.get_cookies()
    better_auth = next(
        (c["value"] for c in cookies if c.get("name") == AUTH_COOKIE and c.get("value")), ""
    )
    cf_clearance = next(
        (c["value"] for c in cookies if c.get("name") == "cf_clearance"), ""
    )

    user = {}
    if isinstance(session, dict):
        user = session.get("user") or {}

    try:
        user_agent = driver.execute_script("return navigator.userAgent")
    except Exception:
        user_agent = ""

    previous = previous or {}
    data = {
        "name": name,
        "email": user.get("email") or previous.get("email") or "",
        "domen": DOMEN,
        "user_id": user.get("id") or previous.get("user_id"),
        "created_at": previous.get("created_at") or now_iso(),
        "updated_at": now_iso(),
        "better_auth": better_auth,
        "cf_clearance": cf_clearance,
        "user_agent": user_agent,
        "cookies": cookies,
        "session": session,
    }

    folder = ACCOUNTS_DIR / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "account.json"
    temp = target.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temp.replace(target)
    return data, target


def capture_account(existing=None):
    keep_open = False
    driver = None
    try:
        keep_open = ask_keep_browser()
        driver, browser_label = make_driver(detach=keep_open)
        driver.get(HOME_URL)
        wait_for_auth_cookie(driver)
        session = fetch_session(driver)
        name = (existing or {}).get("name")
        folder_name = (existing or {}).get("_folder")

        if not name or not folder_name:
            names = {p.name for p in ACCOUNTS_DIR.iterdir() if p.is_dir()} if ACCOUNTS_DIR.exists() else set()
            name, folder_name = choose_folder_name(names)

        data, target = save_account(name, folder_name, driver, session, existing)
        print(f"\n  Аккаунт «{data['name']}» сохранён: {target}")
        if data["email"]:
            print(f"  Почта: {data['email']}")
        else:
            print("  Почта не получена из сессии - проверьте /api/auth/get-session в браузере.")
        if keep_open:
            print("  Браузер оставлен открытым - можно продолжить работу в нём.")
        else:
            print("  Браузер закрыт.")
    except KeyboardInterrupt:
        print("\n  Отменено пользователем.")
    except Exception as exc:
        print(f"\n  Ошибка: {type(exc).__name__}: {exc}")
    finally:
        if driver is not None and not keep_open:
            try:
                driver.quit()
            except Exception:
                pass


def open_in_browser(account):
    keep_open = False
    driver = None
    try:
        keep_open = ask_keep_browser()
        driver, _ = make_driver(detach=keep_open)
        driver.get(HOME_URL)
        for cookie in account.get("cookies") or []:
            try:
                driver.add_cookie(cookie)
            except Exception:
                pass
        driver.refresh()
        name = account.get("name") or account.get("_folder") or "аккаунт"
        print(f"\n  Браузер открыт для «{name}».")
        if keep_open:
            print("  Он останется открытым после возврата в меню - закрывайте окно вручную.")
        else:
            print("  Закрываю браузер...")
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"  Ошибка: {exc}")
    finally:
        if driver is not None and not keep_open:
            try:
                driver.quit()
            except Exception:
                pass


def build_claim_session(account):
    auth = (account.get("better_auth") or "").strip()
    if not auth:
        return None, "нет better_auth токена"

    session = requests.Session()
    session.headers.update({
        "User-Agent": account.get("user_agent") or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"https://{DOMEN}",
        "Content-Type": "application/json",
        "Origin": f"https://{DOMEN}",
    })
    session.cookies.set(AUTH_COOKIE, auth, domain=DOMEN)
    cf = (account.get("cf_clearance") or "").strip()
    if cf:
        session.cookies.set("cf_clearance", cf, domain=DOMEN)
    return session, None


def claim_rewards(account):
    """GET = status, POST = actual claim. The frontend does exactly this."""
    session, error = build_claim_session(account)
    if error:
        return {"ok": False, "message": error}

    try:
        status_response = session.get(CLAIM_URL, timeout=CLAIM_TIMEOUT)
    except requests.RequestException as exc:
        return {"ok": False, "message": f"ошибка запроса статуса: {exc}"}

    if status_response.status_code in (401, 403):
        return {"ok": False, "message": f"HTTP {status_response.status_code} - нужно обновить вход (пункт 2)"}
    if status_response.status_code != 200:
        text = status_response.text[:200].replace("\n", " ")
        return {"ok": False, "message": f"статус: HTTP {status_response.status_code}: {text}"}

    try:
        status = status_response.json()
    except ValueError:
        return {"ok": False, "message": "статус: сервер вернул не JSON"}

    time_remaining = status.get("timeRemaining")
    if status.get("canClaim") is not True:
        extra = ""
        if isinstance(time_remaining, (int, float)) and time_remaining > 0:
            hours = time_remaining / 1000 / 3600
            extra = f", осталось ~{hours:.2f} ч"
        return {"ok": True, "message": f"уже забрано{extra}", "data": status}

    # GET только проверяет доступность. Реальное начисление - через POST.
    try:
        claim_response = session.post(CLAIM_URL, timeout=CLAIM_TIMEOUT)
    except requests.RequestException as exc:
        return {"ok": False, "message": f"ошибка POST-клейма: {exc}"}

    if claim_response.status_code == 429:
        try:
            cooldown = claim_response.json().get("timeRemaining", 0)
        except ValueError:
            cooldown = 0
        hours = (cooldown or 0) / 1000 / 3600
        return {"ok": True, "message": f"на кулдауне, осталось ~{hours:.2f} ч", "data": status}

    if claim_response.status_code in (401, 403):
        return {"ok": False, "message": f"HTTP {claim_response.status_code} - нужно обновить вход (пункт 2)"}
    if claim_response.status_code != 200:
        text = claim_response.text[:200].replace("\n", " ")
        return {"ok": False, "message": f"клейм: HTTP {claim_response.status_code}: {text}"}

    try:
        claimed = claim_response.json()
    except ValueError:
        return {"ok": False, "message": "клейм: сервер вернул не JSON"}

    reward = claimed.get("rewardAmount", "?")
    bonus = claimed.get("prestigeBonus", 0)
    streak = claimed.get("loginStreak")
    parts = [f"получено {reward}"]
    if bonus:
        parts.append(f"бонус престижа +{bonus}")
    if streak:
        parts.append(f"серия {streak} дн.")
    return {"ok": True, "message": ", ".join(parts), "data": claimed}


def claim_rewards_menu(accounts):
    if not accounts:
        print("  Нет аккаунтов для клейма.")
        return

    print("\n--- Daily rewards ---")
    print("  Выбор аккаунтов: 1 | 1-3 | 1,3,5 | all")
    selection = input("  Аккаунты: ").strip()
    indices, error = parse_selection(selection, len(accounts))
    if error:
        print(f"  {error}")
        return

    for index in indices:
        account = accounts[index]
        name = account.get("name") or account.get("_folder") or "?"
        print(f"\n  [{name}] проверяю...")
        result = claim_rewards(account)
        status = "OK" if result["ok"] else "ERR"
        print(f"  [{name}] {status}: {result['message']}")


def choose_account(accounts):
    if not accounts:
        print("  Нет аккаунтов.")
        return None
    raw = input("  Номер аккаунта: ").strip()
    if not raw.isdigit() or not 1 <= int(raw) <= len(accounts):
        print("  Неверный номер.")
        return None
    return accounts[int(raw) - 1]


def copy_to_clipboard(text):
    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except Exception:
        pass

    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        root.clipboard_clear()
        root.clipboard_append(text)
        root.update()
        root.destroy()
        return True
    except Exception:
        return False


def copy_better_auth_menu(accounts):
    if not accounts:
        print("  Нет аккаунтов.")
        return

    account = choose_account(accounts)
    if not account:
        return

    name = account.get("name") or account.get("_folder") or "?"
    token = (account.get("better_auth") or "").strip()
    if not token:
        print(f"  У аккаунта «{name}» нет сохранённого Better Auth токена.")
        return

    if copy_to_clipboard(token):
        print(f"  Better Auth токен аккаунта «{name}» скопирован в буфер обмена.")
    else:
        print(f"  Не удалось скопировать в буфер. Токен аккаунта «{name}»:")
        print(f"  {token}")
        print("  Скопируйте его вручную.")


def account_username(account):
    user = (account.get("session") or {}).get("user") or {}
    value = user.get("username") or account.get("username") or ""
    return str(value).strip().lstrip("@")


def send_cash(account, recipient_username, amount, note="", live=False):
    """POST /api/transfer with type=CASH. Dry-run by default."""
    if not live:
        return {"ok": True, "dry": True, "message": "DRY RUN - запрос не отправлялся"}

    session, error = build_claim_session(account)
    if error:
        return {"ok": False, "message": error}

    payload = {
        "recipientUsername": str(recipient_username).strip().lstrip("@"),
        "type": "CASH",
        "amount": float(amount),
    }
    note = (note or "").strip()
    if note:
        payload["note"] = note[:500]

    try:
        response = session.post(TRANSFER_URL, json=payload, timeout=CLAIM_TIMEOUT)
    except requests.RequestException as exc:
        return {"ok": False, "message": f"ошибка запроса: {exc}"}

    if response.status_code in (401, 403):
        return {"ok": False, "message": f"HTTP {response.status_code} - нужно обновить вход (пункт 2)"}
    if response.status_code != 200:
        text = response.text[:200].replace("\n", " ")
        return {"ok": False, "message": f"HTTP {response.status_code}: {text}"}

    try:
        data = response.json()
    except ValueError:
        return {"ok": False, "message": "сервер вернул не JSON"}

    sent = data.get("amount", amount)
    recipient = data.get("recipient") or payload["recipientUsername"]
    try:
        sent_text = f"{float(sent):.2f}"
    except (TypeError, ValueError):
        sent_text = str(sent)
    return {"ok": True, "message": f"отправлено ${sent_text} → @{recipient}", "data": data}


def send_money_menu(accounts):
    if not accounts:
        print("  Нет аккаунтов.")
        return

    print("\n--- Send $10 from all accounts ---")
    print_accounts(accounts)
    recipient = choose_account(accounts)
    if not recipient:
        return

    recipient_name = recipient.get("name") or recipient.get("_folder") or "?"
    username = account_username(recipient)
    if not username:
        username = input("  Username получателя без @: ").strip().lstrip("@")
    if not username:
        print("  Username получателя не указан.")
        return

    sources = [a for a in accounts if a is not recipient]
    if not sources:
        print("  Нет аккаунтов-источников (кроме получателя).")
        return

    total = len(sources) * TRANSFER_AMOUNT
    print(f"\n  Получатель: @{username} ({recipient_name})")
    print(f"  Источников: {len(sources)} x ${TRANSFER_AMOUNT:.2f} = ${total:.2f}")
    print("  Аккаунт получателя пропускается.")

    live = TRANSFER_LIVE
    if live:
        confirm = input("  Реальный перевод. Введите YES для подтверждения: ").strip()
        if confirm != "YES":
            print("  Отменено.")
            return
    else:
        print("  DRY RUN: запросы не отправляются. Чтобы включить, установите CATPLAY_TRANSFER_LIVE=1.")

    note = input("  Примечание (Enter чтобы пропустить): ").strip()
    ok_count = 0
    for account in sources:
        name = account.get("name") or account.get("_folder") or "?"
        print(f"\n  [{name}] отправляю...")
        result = send_cash(account, username, TRANSFER_AMOUNT, note=note, live=live)
        status = "OK" if result["ok"] else "ERR"
        print(f"  [{name}] {status}: {result['message']}")
        if result["ok"]:
            ok_count += 1
    print(f"\n  Готово: {ok_count}/{len(sources)} успешно.")


def parse_selection(selection, count):
    raw = selection.strip().lower()
    if raw in ("all", "*", "a", "все"):
        return list(range(count)), None

    indices = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)
        if match:
            start, end = int(match.group(1)), int(match.group(2))
            if start > end:
                start, end = end, start
            if start < 1 or end > count:
                return None, f"Диапазон {part} выходит за пределы 1..{count}"
            indices.update(range(start - 1, end))
            continue
        if part.isdigit():
            value = int(part)
            if not 1 <= value <= count:
                return None, f"Номер {value} выходит за пределы 1..{count}"
            indices.add(value - 1)
            continue
        return None, f"Не понял: {part!r} (примеры: 1, 1-3, 1,3,5, all)"

    if not indices:
        return None, "Выбор пуст."
    return sorted(indices), None


def main():
    ACCOUNTS_DIR.mkdir(parents=True, exist_ok=True)
    accounts = load_accounts()

    if not accounts:
        answer = input("Аккаунтов нет. Добавить аккаунт? [Y/n]: ").strip().lower()
        if answer in ("", "y", "yes", "д", "да"):
            print("\n--- Новый аккаунт ---")
            capture_account()
            accounts = load_accounts()

    while True:
        accounts = load_accounts()
        print("\n" + "=" * 84)
        print("Catplay Account Manager")
        print("=" * 84)
        print_accounts(accounts)
        print("\n  1. Добавить аккаунт")
        print("  2. Обновить данные аккаунта (новый вход)")
        print("  3. Открыть аккаунт в браузере")
        print("  4. Claim daily rewards")
        print("  5. Скопировать Better Auth токен аккаунта")
        print("  6. Отправить $10 со всех аккаунтов выбранному")
        print("  7. Выход")

        choice = input("\n  Выбор: ").strip().lower()

        if choice in ("1", "a", "add"):
            print("\n--- Новый аккаунт ---")
            capture_account()
        elif choice in ("2", "u", "update"):
            account = choose_account(accounts)
            if account:
                print(f"\n--- Обновление «{account.get('name')}» ---")
                capture_account(existing=account)
        elif choice in ("3", "o", "open"):
            account = choose_account(accounts)
            if account:
                open_in_browser(account)
        elif choice in ("4", "c", "claim"):
            claim_rewards_menu(accounts)
        elif choice in ("5", "t", "token", "copy", "копировать"):
            copy_better_auth_menu(accounts)
        elif choice in ("6", "s", "send", "перевод", "отправить"):
            send_money_menu(accounts)
        elif choice in ("7", "q", "exit", "quit", "выход"):
            print("Выход.")
            break
        else:
            print("  Неизвестный пункт меню.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nВыход.")
        sys.exit(0)
