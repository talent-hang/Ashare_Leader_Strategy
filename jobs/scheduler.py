"""Windows 系统计划任务管理入口（将盘后复盘任务注册为每个交易日 16:00 自动执行）。

示例用法:
  # 注册或更新 Windows 计划任务（周一至周五 16:00 执行）
  python jobs/scheduler.py install

  # 查看当前计划任务状态与下次运行时间
  python jobs/scheduler.py status

  # 立即手动触发一次（用于验证任务计划环境可正常运行）
  python jobs/scheduler.py run-now

  # 卸载计划任务
  python jobs/scheduler.py uninstall
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.paths import load_yaml_config  # noqa: E402


def _get_schedule_cfg(section: str = "post_market") -> dict:
    cfg = load_yaml_config("schedule.yaml")
    return cfg.get(section, {})


def _python_exe() -> Path:
    venv_py = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    return venv_py if venv_py.exists() else Path(sys.executable)


def _run_ps(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
    )


def install_task(section: str = "post_market") -> int:
    cfg = _get_schedule_cfg(section)
    task_name = str(cfg.get("task_name", "AShare_Leader_Cycle_PostMarket"))
    trigger_time = str(cfg.get("trigger_time", "16:00"))
    days = cfg.get("days_of_week", ["MON", "TUE", "WED", "THU", "FRI"])
    extra_args = cfg.get("extra_args", ["--strict-today"])
    start_when_avail = bool(cfg.get("start_when_available", True))
    desc = str(cfg.get("description", "A股龙头战法盘后复盘自动化任务"))

    day_map = {
        "MON": "Monday",
        "TUE": "Tuesday",
        "WED": "Wednesday",
        "THU": "Thursday",
        "FRI": "Friday",
        "SAT": "Saturday",
        "SUN": "Sunday",
    }
    ps_days = ", ".join(day_map.get(d.upper(), d) for d in days)
    py_exe = str(_python_exe())
    job_script = str(PROJECT_ROOT / "jobs" / "post_market_job.py")
    arg_str = f'"{job_script}" ' + " ".join(str(a) for a in extra_args)

    start_avail_flag = "-StartWhenAvailable" if start_when_avail else ""
    net_flags = "-RunOnlyIfNetworkAvailable -RestartCount 6 -RestartInterval (New-TimeSpan -Minutes 5)"

    # 使用 PowerShell ScheduledTasks 模块注册：支持中文描述、指定工作目录、断网等待/失败重试及无弹窗后台运行
    ps_script = f"""
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute '{py_exe}' -Argument '{arg_str.replace("'", "''")}' -WorkingDirectory '{PROJECT_ROOT}'
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek {ps_days} -At '{trigger_time}'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries {start_avail_flag} {net_flags} -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName '{task_name}' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description '{desc}' -Force | Out-Null
Get-ScheduledTaskInfo -TaskName '{task_name}' | Select-Object TaskName, NextRunTime, LastRunTime, LastTaskResult | Format-List
"""
    res = _run_ps(ps_script)
    if res.returncode != 0:
        print("注册计划任务失败:", res.stderr or res.stdout, file=sys.stderr)
        return res.returncode
    print(f"已成功注册 Windows 计划任务 [{task_name}]（每周 {ps_days} {trigger_time} 自动运行）")
    print(res.stdout.strip())
    return 0


def _task_name(section: str = "post_market") -> str:
    cfg = _get_schedule_cfg(section)
    return str(cfg.get("task_name", "AShare_Leader_Cycle_PostMarket"))


def status_task(section: str = "post_market") -> int:
    task_name = _task_name(section)
    ps_script = f"""
$t = Get-ScheduledTask -TaskName '{task_name}' -ErrorAction SilentlyContinue
if (-not $t) {{
    Write-Output 'NOT_FOUND'
    exit 1
}}
$info = Get-ScheduledTaskInfo -TaskName '{task_name}'
[PSCustomObject]@{{
    TaskName = $t.TaskName
    State = $t.State
    Execute = $t.Actions[0].Execute
    Arguments = $t.Actions[0].Arguments
    WorkingDirectory = $t.Actions[0].WorkingDirectory
    NextRunTime = $info.NextRunTime
    LastRunTime = $info.LastRunTime
    LastTaskResult = $info.LastTaskResult
}} | Format-List
"""
    res = _run_ps(ps_script)
    if res.returncode != 0:
        print(f"未找到计划任务 [{task_name}]")
        return 1
    print(res.stdout.strip())
    return 0


def run_now_task(section: str = "post_market") -> int:
    task_name = _task_name(section)
    res = subprocess.run(["schtasks", "/Run", "/TN", task_name], capture_output=True, text=True)
    if res.returncode != 0:
        print("触发失败:", res.stderr or res.stdout, file=sys.stderr)
        return res.returncode
    print(res.stdout.strip())
    return 0


def uninstall_task(section: str = "post_market") -> int:
    task_name = _task_name(section)
    res = subprocess.run(["schtasks", "/Delete", "/TN", task_name, "/F"], capture_output=True, text=True)
    if res.returncode != 0:
        print("卸载失败:", res.stderr or res.stdout, file=sys.stderr)
        return res.returncode
    print(f"已卸载计划任务 [{task_name}]")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="管理 A 股盘后复盘 Windows 计划任务")
    parser.add_argument(
        "action",
        choices=["install", "status", "run-now", "uninstall"],
        help="install=注册/更新任务, status=查看状态, run-now=立即执行一次, uninstall=删除任务",
    )
    parser.add_argument(
        "--job",
        choices=["post_market"],
        default="post_market",
        help="选择管理的定时任务（post_market=盘后复盘）",
    )
    args = parser.parse_args()
    actions = {
        "install": install_task,
        "status": status_task,
        "run-now": run_now_task,
        "uninstall": uninstall_task,
    }
    return actions[args.action](args.job)


if __name__ == "__main__":
    raise SystemExit(main())
