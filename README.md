# Catplay Account Manager
Manager for all your accounts on Catplay coded with Selenium. The data of each account is saved in a separate folder `accounts/AccountName`.

## Launch
Requires Python with selenium installed and Chrome or Edge installed. Selenium 4 controls the driver itself, if there is a browser in the system.

## How it works
1. At the first launch (or via the `1` option), the script asks for the account name.
2. An empty browser window opens on `https://catplay.org /`.
3. You log in/register manually.
4. The script waits for the cookie `__Secure-better-auth.session_token`, requests `/api/auth/get-session`, and saves the data to `accounts/<Name>/account.json`.
5. In the main menu, you can see a list of accounts with the name and email.

## What is saved
In `accounts/<Name>/account.json`:
- `name` — the name;
- `email` — email from the session (if Catplay returns it);
- `better_auth` — value of `__Secure-better-auth.session_token`;
- `cf_clearance`, `cookies`, `user_agent`, `session`, timestamps.

## Security
File `account.json` contains live tokens — do not publish the `accounts` folder <b>ever</b>.