"""Command line: python -m autoapply <command>"""
from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler

from . import config, mailer, naukri, runner, wizard


def _log_to_file() -> None:
    folder = config.ROOT / "data"
    folder.mkdir(exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(folder / "autoapply.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    if sys.stderr:  # None when started by Task Scheduler with pythonw
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=handlers)


def main() -> int:
    parser = argparse.ArgumentParser(prog="auto-apply")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="search, apply and email now")
    run.add_argument("--scheduled", action="store_true", help="do nothing if it already ran today")
    commands.add_parser("setup", help="answer the setup questions")
    commands.add_parser("login", help="log in to Naukri")
    commands.add_parser("password", help="save the Gmail app password")
    commands.add_parser("test-email", help="send a sample application to yourself")
    commands.add_parser("live", help="really apply and send emails from now on")
    commands.add_parser("practice", help="go back to only showing what would happen")
    args = parser.parse_args()
    _log_to_file()
    log = logging.getLogger("autoapply")
    try:
        if args.command == "setup":
            wizard.run()
            return 0
        cfg = config.load()
        if args.command == "run":
            data = runner.run(cfg, scheduled=args.scheduled)
            return 1 if data and data["problems"] else 0
        if args.command == "login":
            print("Log in to Naukri in the window that opens. Use your email and password, or an OTP:")
            print("'Sign in with Google' usually refuses windows opened by a program.")
            with runner.single_instance(), naukri.browser(cfg) as context:
                page = context.pages[0] if context.pages else context.new_page()
                done = naukri.login(page)
            print("Logged in. This stays saved on this laptop." if done else "Not logged in. Please try again.")
            return 0 if done else 1
        if args.command == "password":
            wizard.password(cfg["profile"]["email"])
        elif args.command == "test-email":
            mailer.send_test(cfg)
            print(f"Sent a sample to {cfg['profile']['email']}.")
        else:
            config.set_live(args.command == "live")
            print("LIVE: the next run will really apply and send emails." if args.command == "live"
                  else "Practice mode: nothing will be sent.")
        return 0
    except runner.AlreadyRunning:
        log.info("Auto-Apply is already running.")
        return 0
    except (config.ConfigError, mailer.MailError) as exc:
        log.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
