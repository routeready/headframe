"""Generate the two launchd LaunchAgents from .env (§22.1) — macOS only.

- com.routeready.headframe.api    → uvicorn app.main:app (RUN_SCHEDULER=false)
- com.routeready.headframe.worker → python -m app.worker

Writes plists to ~/Library/LaunchAgents and logs to ~/Library/Logs/headframe/.
Load with: launchctl load ~/Library/LaunchAgents/com.routeready.headframe.*.plist
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings

PLIST_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{label}</string>
    <key>ProgramArguments</key>
    <array>
{program_args}
    </array>
    <key>WorkingDirectory</key>
    <string>{workdir}</string>
    <key>KeepAlive</key>
    <true/>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/opt/homebrew/bin:/usr/bin:/bin</string>
        <key>RUN_SCHEDULER</key>
        <string>{run_scheduler}</string>
    </dict>
    <key>StandardOutPath</key>
    <string>{log}</string>
    <key>StandardErrorPath</key>
    <string>{log}</string>
</dict>
</plist>
"""


def main() -> None:
    settings = get_settings()
    repo = Path(__file__).resolve().parent.parent
    venv = repo / ".venv" / "bin"
    agents_dir = Path.home() / "Library" / "LaunchAgents"
    logs_dir = Path.home() / "Library" / "Logs" / "headframe"
    agents_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    def args(*items: str) -> str:
        return "\n".join(f"        <string>{i}</string>" for i in items)

    api_plist = PLIST_TEMPLATE.format(
        label="com.routeready.headframe.api",
        program_args=args(
            str(venv / "uvicorn"), "app.main:app",
            "--host", settings.BIND_HOST,  # the Tailscale IP in prod (§22.2)
            "--port", str(settings.API_PORT),
        ),
        workdir=str(repo),
        run_scheduler="false",
        log=str(logs_dir / "api.log"),
    )
    worker_plist = PLIST_TEMPLATE.format(
        label="com.routeready.headframe.worker",
        program_args=args(str(venv / "python"), "-m", "app.worker"),
        workdir=str(repo),
        run_scheduler="true",
        log=str(logs_dir / "worker.log"),
    )

    for name, content in (
        ("com.routeready.headframe.api.plist", api_plist),
        ("com.routeready.headframe.worker.plist", worker_plist),
    ):
        target = agents_dir / name
        target.write_text(content)
        print(f"wrote {target}")
    print("\nload with:")
    print("  launchctl load ~/Library/LaunchAgents/com.routeready.headframe.api.plist")
    print("  launchctl load ~/Library/LaunchAgents/com.routeready.headframe.worker.plist")


if __name__ == "__main__":
    main()
