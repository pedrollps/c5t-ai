"""Run a resumable terminal conversation with optional notes and critique."""

import argparse
from pathlib import Path

from .project import Project


def main():
    p = argparse.ArgumentParser()
    p.add_argument("project")
    p.add_argument("--root", type=Path, default=Path.home() / ".c5t-projects")
    p.add_argument("--memory", type=Path)
    p.add_argument("--model", default="default")
    p.add_argument("--reviewer")
    p.add_argument("--gateway", type=Path, help="route default author via this gateway config")
    args = p.parse_args()
    session = Project(args.root, args.project, args.model, args.memory, args.gateway)
    print("Project", args.project, "| /note TEXT | /history | /review | /quit")
    loop(session, args)


def loop(session, args):
    while True:
        try:
            text = input("> ").strip()
        except EOFError:
            return
        if text == "/quit":
            return
        if not text:
            continue
        try:
            dispatch(session, args, text)
        except (RuntimeError, ValueError, TimeoutError) as exc:
            print("Turn stopped.", exc)


def dispatch(session, args, text):
    if text == "/history":
        for t in session.history():
            print(t["by"], t["text"])
    elif text.startswith("/note "):
        session.stage("note", "owner", "--text=" + text[6:])
        print("Saved as unverified.")
    elif text == "/review" and not args.reviewer:
        print("Set --model and --reviewer first.")
    else:
        review = args.reviewer if text == "/review" else None
        print(session.talk("Critique the previous proposal." if review else text, review))


if __name__ == "__main__":
    main()
