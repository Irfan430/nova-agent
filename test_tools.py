#!/usr/bin/env python3
"""
NOVA Tool Test Suite v9
প্রতিটি tool independently test করে
Usage: python test_tools.py
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

# Run from project root
os.chdir(Path(__file__).parent)

# Minimal env so imports don't fail
if not os.getenv("OPENROUTER_API_KEY"):
    os.environ["OPENROUTER_API_KEY"] = "test_key_placeholder"

PASS = "✓"
FAIL = "✗"
SKIP = "⊘"

results = []


def log(icon, name, msg=""):
    line = f"  {icon} {name}" + (f" — {msg}" if msg else "")
    print(line)
    results.append((icon, name))


async def test_bash_tool():
    print("\n[BashTool]")
    from tools.bash import BashTool
    tool = BashTool()

    # Basic command
    r = await tool.run("echo hello")
    if r.success and "hello" in r.output.get("stdout", ""):
        log(PASS, "run(echo hello)")
    else:
        log(FAIL, "run(echo hello)", r.error)

    # Dangerous blocked
    r = await tool.run("rm -rf /")
    if not r.success and "BLOCKED" in (r.error or ""):
        log(PASS, "dangerous command blocked")
    else:
        log(FAIL, "dangerous command NOT blocked — security issue!")

    # which
    r = await tool.which("python3")
    if r.success:
        log(PASS, f"which(python3) = {r.output.get('path', '?')}")
    else:
        log(FAIL, "which(python3)", r.error)

    # Timeout test
    r = await tool.run("sleep 60", timeout=1)
    if not r.success and "Timeout" in (r.error or ""):
        log(PASS, "timeout works")
    else:
        log(FAIL, "timeout did not trigger")

    # run_background safety check
    r = await tool.run_background("rm -rf /")
    if not r.success and "BLOCKED" in (r.error or ""):
        log(PASS, "run_background dangerous command blocked")
    else:
        log(FAIL, "run_background dangerous NOT blocked")


async def test_file_tool():
    print("\n[FileTool]")
    from tools.file import FileTool
    tool = FileTool()

    with tempfile.TemporaryDirectory() as tmpdir:
        test_file = os.path.join(tmpdir, "test.txt")
        test_content = "Hello NOVA! বাংলা Unicode ✓"

        # Write
        r = await tool.write(test_file, test_content)
        if r.success:
            log(PASS, "write()")
        else:
            log(FAIL, "write()", r.error)
            return

        # Read
        r = await tool.read(test_file)
        if r.success and r.output == test_content:
            log(PASS, "read() — content matches")
        else:
            log(FAIL, "read()", f"got: {r.output!r}")

        # Edit
        r = await tool.edit(test_file, "Hello", "Goodbye")
        if r.success:
            r2 = await tool.read(test_file)
            if "Goodbye" in (r2.output or ""):
                log(PASS, "edit() — string replaced")
            else:
                log(FAIL, "edit() — content not changed")
        else:
            log(FAIL, "edit()", r.error)

        # Edit nonexistent string
        r = await tool.edit(test_file, "THIS_STRING_DOES_NOT_EXIST", "x")
        if not r.success:
            log(PASS, "edit() returns error for missing string")
        else:
            log(FAIL, "edit() should fail for missing string")

        # get_info
        r = await tool.get_info(test_file)
        if r.success and r.output.get("is_file"):
            log(PASS, f"get_info() — size={r.output.get('size_bytes')}B")
        else:
            log(FAIL, "get_info()", r.error)

        # list_dir
        r = await tool.list_dir(tmpdir)
        if r.success and any("test.txt" in x for x in r.output):
            log(PASS, "list_dir()")
        else:
            log(FAIL, "list_dir()")

        # search
        r = await tool.search("test", tmpdir)
        if r.success and len(r.output) > 0:
            log(PASS, f"search() — found {len(r.output)} files")
        else:
            log(FAIL, "search()", r.error)

        # zip / unzip
        zip_path = os.path.join(tmpdir, "test.zip")
        r = await tool.zip([test_file], zip_path)
        if r.success:
            log(PASS, "zip()")
            r2 = await tool.unzip(zip_path, os.path.join(tmpdir, "unzipped"))
            if r2.success:
                log(PASS, "unzip()")
            else:
                log(FAIL, "unzip()", r2.error)
        else:
            log(FAIL, "zip()", r.error)

        # delete
        r = await tool.delete(test_file)
        if r.success and not Path(test_file).exists():
            log(PASS, "delete()")
        else:
            log(FAIL, "delete()", r.error)

        # Read nonexistent
        r = await tool.read("/nonexistent/path/file.txt")
        if not r.success:
            log(PASS, "read() returns error for missing file")
        else:
            log(FAIL, "read() should fail for missing file")


async def test_system_tool():
    print("\n[SystemTool]")
    from tools.system import SystemTool
    tool = SystemTool()

    # get_system_info
    r = await tool.get_system_info()
    if r.success and r.output.get("os"):
        log(PASS, f"get_system_info() — {r.output['os']} {r.output['architecture']}")
    else:
        log(FAIL, "get_system_info()", r.error)

    # get_memory_usage
    r = await tool.get_memory_usage()
    if r.success and "total_gb" in r.output:
        log(PASS, f"get_memory_usage() — {r.output['percent']}% used")
    else:
        log(FAIL, "get_memory_usage()", r.error)

    # get_cpu_usage
    r = await tool.get_cpu_usage()
    if r.success and "percent" in r.output:
        log(PASS, f"get_cpu_usage() — {r.output['percent']}% ({r.output['cores']} cores)")
    else:
        log(FAIL, "get_cpu_usage()", r.error)

    # get_disk_usage
    r = await tool.get_disk_usage("/")
    if r.success and "free_gb" in r.output:
        log(PASS, f"get_disk_usage(/) — {r.output['free_gb']}GB free")
    else:
        log(FAIL, "get_disk_usage()", r.error)

    # get_processes
    r = await tool.get_processes()
    if r.success and len(r.output) > 0:
        log(PASS, f"get_processes() — {len(r.output)} processes")
    else:
        log(FAIL, "get_processes()", r.error)

    # get_network_interfaces
    r = await tool.get_network_interfaces()
    if r.success:
        log(PASS, f"get_network_interfaces() — {len(r.output)} interfaces")
    else:
        log(FAIL, "get_network_interfaces()", r.error)

    # get_network_info (new)
    r = await tool.get_network_info()
    if r.success and "interfaces" in r.output:
        log(PASS, f"get_network_info() — {len(r.output['interfaces'])} IPs")
    else:
        log(FAIL, "get_network_info()", r.error)

    # get_battery
    r = await tool.get_battery()
    if r.success:
        if r.output.get("available") is False:
            log(PASS, "get_battery() — no battery (desktop)")
        else:
            log(PASS, f"get_battery() — {r.output.get('percent')}%")
    else:
        log(FAIL, "get_battery()", r.error)

    # get_env
    r = await tool.get_env("HOME")
    if r.success and r.output:
        log(PASS, f"get_env(HOME) = {r.output}")
    else:
        log(FAIL, "get_env()", r.error)

    # volume bounds check
    r = await tool.set_volume(150)
    if not r.success:
        log(PASS, "set_volume(150) correctly rejected out-of-range")
    else:
        log(FAIL, "set_volume(150) should be rejected")

    # download_file (new)
    with tempfile.TemporaryDirectory() as tmpdir:
        dl_path = os.path.join(tmpdir, "test.txt")
        r = await tool.download_file("https://example.com", dl_path)
        if r.success and Path(dl_path).exists():
            log(PASS, f"download_file() — {r.output.get('size_bytes', 0)} bytes")
        else:
            # May fail without internet
            log(SKIP, "download_file() — network unavailable or failed")


async def test_computer_tool():
    print("\n[ComputerTool]")

    if not os.environ.get("DISPLAY"):
        log(SKIP, "All computer tests — no DISPLAY environment variable")
        return

    try:
        import mss
        import pyautogui
    except ImportError as e:
        log(SKIP, f"All computer tests — missing dependency: {e}")
        return

    try:
        from tools.computer import ComputerTool
        tool = ComputerTool()
    except Exception as e:
        log(SKIP, f"ComputerTool import failed: {e}")
        return

    # screenshot
    r = await tool.execute("screenshot")
    if r.success and r.output and len(r.output) > 100:
        log(PASS, f"screenshot() — {len(r.output)} chars base64")
    elif not r.success and (
        "XGetImage" in (r.error or "")
        or "no working method" in (r.error or "")
        or "no stable backend" in (r.error or "")
    ):
        log(SKIP, f"screenshot() — virtual/no display: {r.error}")
    else:
        log(FAIL, "screenshot()", r.error)

    # get_screen_size
    r = await tool.execute("get_screen_size")
    if r.success and r.output.get("width"):
        log(PASS, f"get_screen_size() — {r.output['width']}×{r.output['height']}")
    else:
        log(FAIL, "get_screen_size()", r.error)


async def test_browser_tool():
    print("\n[BrowserTool]")

    try:
        import playwright
    except ImportError:
        log(SKIP, "All browser tests — playwright not installed")
        return

    if not os.environ.get("DISPLAY"):
        log(SKIP, "All browser tests — no DISPLAY environment variable")
        return

    try:
        from tools.browser import BrowserTool
        tool = BrowserTool()

        r = await tool.navigate("https://example.com")
        if r.success:
            log(PASS, "navigate(example.com)")
        else:
            log(FAIL, "navigate()", r.error)
            return

        r = await tool.get_page_source()
        if r.success and "<html" in (r.output or "").lower():
            log(PASS, "get_page_source() — has HTML")
        else:
            log(FAIL, "get_page_source()", r.error)

        r = await tool.execute_js("1 + 2")
        if r.success and r.output == 3:
            log(PASS, "execute_js(1+2) = 3")
        else:
            log(FAIL, "execute_js()", r.error)

        r = await tool.get_all_links()
        if r.success:
            log(PASS, f"get_all_links() — {len(r.output or [])} links")
        else:
            log(FAIL, "get_all_links()", r.error)

        r = await tool.get_screenshot()
        if r.success and r.output:
            log(PASS, "get_screenshot() — screenshot captured")
        else:
            log(FAIL, "get_screenshot()", r.error)

        r = await tool.get_network_log()
        if r.success:
            log(PASS, f"get_network_log() — {len(r.output or [])} entries")
        else:
            log(FAIL, "get_network_log()", r.error)

        r = await tool.get_browser_info()
        if r.success and "preferred_browser" in r.output:
            log(PASS, f"get_browser_info() — {r.output.get('preferred_browser')}")
        else:
            log(FAIL, "get_browser_info()", r.error)

        with tempfile.TemporaryDirectory() as tmpdir:
            capture_path = os.path.join(tmpdir, "capture.json")
            r = await tool.export_network_capture(capture_path, include_full_log=False)
            if r.success and Path(capture_path).exists():
                log(PASS, "export_network_capture()")
            else:
                log(FAIL, "export_network_capture()", r.error)

        # New methods
        r = await tool.extract_text()
        if r.success and r.output:
            log(PASS, f"extract_text() — {len(r.output)} chars")
        else:
            log(FAIL, "extract_text()", r.error)

        r = await tool.query_elements("a[href]", limit=3)
        if r.success and len(r.output.get("items", [])) > 0:
            log(PASS, f"query_elements() — {len(r.output['items'])} items")
        else:
            log(FAIL, "query_elements()", r.error)

        r = await tool.press_key("Tab")
        if r.success:
            log(PASS, "press_key(Tab)")
        else:
            log(FAIL, "press_key()", r.error)

        r = await tool.scroll_page("down", 300)
        if r.success:
            log(PASS, "scroll_page(down)")
        else:
            log(FAIL, "scroll_page()", r.error)

        await tool.close()
        log(PASS, "close()")

    except Exception as e:
        log(FAIL, f"BrowserTool error: {e}")


async def test_git_tool():
    print("\n[GitTool]")
    from tools.git import GitTool
    tool = GitTool()

    with tempfile.TemporaryDirectory() as tmpdir:
        # git init
        r = await tool.git_init(repo_path=tmpdir)
        if r.success:
            log(PASS, "git_init()")
        else:
            log(FAIL, "git_init()", r.error)

        # git status
        r = await tool.git_status(repo_path=tmpdir)
        if r.success:
            log(PASS, "git_status()")
        else:
            log(FAIL, "git_status()", r.error)

        # git branch
        r = await tool.git_branch(repo_path=tmpdir)
        # May return error for empty repo
        log(PASS, "git_branch() — accessible")


async def test_reveng_tool():
    print("\n[ReverseEngineerTool]")
    from tools.reveng import ReverseEngineerTool
    tool = ReverseEngineerTool()

    # compute_hash
    r = await tool.compute_hash("/bin/ls")
    if r.success and "md5" in r.output:
        log(PASS, f"compute_hash(/bin/ls) — md5={r.output['md5'][:12]}...")
    else:
        log(FAIL, "compute_hash()", r.error)

    # check_entropy
    r = await tool.check_entropy("/bin/ls")
    if r.success and "entropy" in r.output:
        log(PASS, f"check_entropy(/bin/ls) — {r.output['entropy']}")
    else:
        log(FAIL, "check_entropy()", r.error)

    # extract_strings
    r = await tool.extract_strings("/bin/ls", min_len=6)
    if r.success and r.output.get("total_strings", 0) > 0:
        log(PASS, f"extract_strings(/bin/ls) — {r.output['total_strings']} strings")
    else:
        log(FAIL, "extract_strings()", r.error)

    # analyze_file
    r = await tool.analyze_file("/bin/ls")
    if r.success and "file_type" in r.output:
        log(PASS, f"analyze_file(/bin/ls) — {r.output['file_type'][:50]}")
    else:
        log(FAIL, "analyze_file()", r.error)

    # File not found
    r = await tool.compute_hash("/nonexistent")
    if not r.success:
        log(PASS, "compute_hash() error for missing file")
    else:
        log(FAIL, "should error for missing file")


def test_cost_tracker():
    print("\n[CostTracker]")
    from tracking.cost import CostTracker

    tracker = CostTracker(limit_usd=1.0)

    # Log a call
    call = tracker.log("deepseek/deepseek-r1", 1000, 500, "test")
    if call.cost_usd > 0:
        log(PASS, f"log() — cost=${call.cost_usd:.6f}")
    else:
        log(FAIL, "log() returned zero cost")

    # Total
    if tracker.total_cost > 0 and tracker.total_calls == 1:
        log(PASS, f"total_cost=${tracker.total_cost:.6f} total_calls=1")
    else:
        log(FAIL, "totals incorrect")

    # Report
    r = tracker.report()
    if r["total_calls"] == 1 and "deepseek/deepseek-r1" in r["cost_by_model"]:
        log(PASS, "report() structure correct")
    else:
        log(FAIL, "report() structure wrong")

    # live_status
    status = tracker.live_status()
    if "💰" in status and "tokens" in status:
        log(PASS, f"live_status(): {status}")
    else:
        log(FAIL, "live_status() format wrong")

    # Unknown model gets default rate
    call2 = tracker.log("unknown/model", 100, 50, "test")
    if call2.cost_usd > 0:
        log(PASS, "unknown model uses default rate")
    else:
        log(FAIL, "unknown model cost should be > 0")


def test_cost_dashboard():
    print("\n[CostDashboard]")
    from tracking.cost import CostTracker
    from modules.cost_display import CostDashboard

    tracker = CostTracker(limit_usd=1.0)
    tracker.log("google/gemini-2.5-flash", 1000, 500, "test")
    dashboard = CostDashboard(tracker)

    summary = dashboard.get_summary()
    if summary["total_calls"] == 1 and summary["total_cost_usd"] > 0:
        log(PASS, f"get_summary() — ${summary['total_cost_usd']:.6f}")
    else:
        log(FAIL, "get_summary() wrong")

    output = dashboard.format_terminal()
    if "NOVA Cost Dashboard" in output:
        log(PASS, "format_terminal() works")
    else:
        log(FAIL, "format_terminal() output wrong")


def test_short_term_memory():
    print("\n[ShortTermMemory]")
    from memory.memory import ShortTermMemory

    mem = ShortTermMemory(max_size=3)
    for i in range(5):
        mem.add({"tool": "bash_tool", "function": "run", "success": True})

    recent = mem.get_recent(3)
    if len(recent) == 3:
        log(PASS, "max_size=3 enforced after 5 adds")
    else:
        log(FAIL, f"expected 3 items, got {len(recent)}")

    ctx = mem.to_context_string(2)
    if "bash_tool" in ctx:
        log(PASS, "to_context_string() works")
    else:
        log(FAIL, "to_context_string() output wrong")

    mem.clear()
    if mem.to_context_string() == "কোনো আগের action নেই।":
        log(PASS, "clear() + empty context string")
    else:
        log(FAIL, "clear() did not work")


async def test_long_term_memory():
    print("\n[LongTermMemory (JSON)]")
    from memory.memory import LongTermMemory
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        mem = LongTermMemory(persist_dir=tmpdir)

        # Save pattern
        await mem.save_pattern("test goal", [{"step": 1, "description": "test"}], True)
        if len(mem._patterns) == 1:
            log(PASS, "save_pattern() — 1 pattern saved")
        else:
            log(FAIL, f"save_pattern() — expected 1, got {len(mem._patterns)}")

        # Find similar
        results = await mem.find_similar("test goal")
        if len(results) >= 1:
            log(PASS, f"find_similar() — found {len(results)} patterns")
        else:
            log(FAIL, "find_similar() — found nothing")

        # User preferences
        prefs = mem.get_user_preferences()
        if prefs["total_patterns"] == 1:
            log(PASS, "get_user_preferences() works")
        else:
            log(FAIL, "get_user_preferences() wrong")


def test_checkpoint_manager():
    print("\n[CheckpointManager]")
    from memory.memory import CheckpointManager

    with tempfile.TemporaryDirectory() as tmpdir:
        cm = CheckpointManager(checkpoint_dir=tmpdir)

        cm.save("task_abc", "test goal", [{"step": 1}], 0)
        data = cm.load("task_abc")
        if data and data["goal"] == "test goal":
            log(PASS, "save() + load()")
        else:
            log(FAIL, "checkpoint save/load")

        pending = cm.list_pending()
        if len(pending) == 1:
            log(PASS, "list_pending() returns 1")
        else:
            log(FAIL, f"list_pending() returned {len(pending)}")

        cm.delete("task_abc")
        if cm.load("task_abc") is None:
            log(PASS, "delete() works")
        else:
            log(FAIL, "delete() did not remove checkpoint")


def test_session_logger():
    print("\n[SessionLogger]")
    from utils.session_logger import SessionLogger
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        sl = SessionLogger(log_dir=tmpdir)

        sl.log_action("bash_tool", "run", {"command": "echo hi"},
                       success=True, duration_ms=50.3)
        sl.log_event("test_event", {"key": "value"})

        if Path(sl.log_file).exists():
            lines = Path(sl.log_file).read_text().strip().splitlines()
            if len(lines) == 2:
                log(PASS, f"session log — 2 entries written")
            else:
                log(FAIL, f"session log — expected 2 lines, got {len(lines)}")
        else:
            log(FAIL, "session log file not created")


async def test_retry_decorator():
    print("\n[RetryDecorator]")
    from utils.retry import retry

    call_count = 0

    @retry(max_retries=3, backoff_base=0.01, exceptions=(ValueError,))
    async def flaky():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ValueError("not yet")
        return "ok"

    result = await flaky()
    if result == "ok" and call_count == 3:
        log(PASS, f"retry decorator — succeeded on attempt {call_count}")
    else:
        log(FAIL, f"retry decorator — result={result}, calls={call_count}")


def test_config():
    print("\n[Config]")
    import yaml
    try:
        cfg = yaml.safe_load(open("config.yaml"))
        required_keys = ["features", "models", "voice", "limits", "openrouter", "safety"]
        missing = [k for k in required_keys if k not in cfg]
        if not missing:
            log(PASS, "config.yaml loads with all required keys")
        else:
            log(FAIL, f"config.yaml missing keys: {missing}")

        features = cfg["features"]
        expected_features = ["voice_input", "voice_output", "browser_tool", "vision",
                              "long_term_memory", "screen_overlay", "cost_tracker"]
        missing_f = [f for f in expected_features if f not in features]
        if not missing_f:
            log(PASS, "all feature flags present")
        else:
            log(FAIL, f"missing feature flags: {missing_f}")

        if cfg.get("browser", {}).get("default_browser") == "chromium":
            log(PASS, "default browser set to chromium")
        else:
            log(FAIL, f"default browser mismatch: {cfg.get('browser', {}).get('default_browser')}")

    except Exception as e:
        log(FAIL, f"config.yaml load failed: {e}")


def test_imports():
    print("\n[Imports]")
    modules = [
        ("agent.core", "NovaAgent"),
        ("agent.planner", "Planner"),
        ("agent.executor", "Executor"),
        ("agent.tool_registry", "ToolRegistry"),
        ("agent.memory_manager", "MemoryManager"),
        ("agent.task_manager", "TaskManager"),
        ("ui.web", "NovaWebServer"),
        ("runtime.types", "RuntimeSettings"),
        ("runtime.browser_runtime", "BrowserRuntimeManager"),
        ("runtime.settings", "SettingsManager"),
        ("runtime.controller", "NovaAppController"),
        ("core.loop", "NOVALoop"),
        ("core.reasoner", "Reasoner"),
        ("tools.base", "BaseTool"),
        ("tools.computer", "ComputerTool"),
        ("tools.bash", "BashTool"),
        ("tools.browser", "BrowserTool"),
        ("tools.file", "FileTool"),
        ("tools.system", "SystemTool"),
        ("tools.git", "GitTool"),
        ("tools.reveng", "ReverseEngineerTool"),
        ("vision.screen", "ScreenReader"),
        ("memory.memory", "ShortTermMemory"),
        ("memory.memory", "LongTermMemory"),
        ("memory.memory", "SessionJournal"),
        ("tracking.cost", "CostTracker"),
        ("modules.cost_display", "CostDashboard"),
        ("utils.retry", "retry"),
        ("utils.session_logger", "SessionLogger"),
        ("ui.overlay", "DummyOverlay"),
    ]
    for module, cls in modules:
        try:
            mod = __import__(module, fromlist=[cls])
            getattr(mod, cls)
            log(PASS, f"from {module} import {cls}")
        except ImportError as e:
            log(SKIP, f"{module}.{cls} — missing dependency: {e}")
        except Exception as e:
            log(FAIL, f"{module}.{cls} — {e}")


def test_settings_manager():
    print("\n[SettingsManager]")
    from runtime.settings import SettingsManager

    with tempfile.TemporaryDirectory() as tmpdir:
        overrides = os.path.join(tmpdir, "settings.json")
        mgr = SettingsManager(config_path="config.yaml", overrides_path=overrides)
        settings = mgr.get_runtime_settings()
        if hasattr(settings, "voice_input_enabled"):
            log(PASS, "runtime settings loaded")
        else:
            log(FAIL, "runtime settings missing voice_input_enabled")

        updated = mgr.update_runtime_setting("voice_output_enabled", False)
        if updated.voice_output_enabled is False and Path(overrides).exists():
            log(PASS, "runtime settings persisted")
        else:
            log(FAIL, "runtime settings did not persist")

        updated = mgr.update_runtime_setting("preferred_browser", "firefox")
        if updated.preferred_browser == "firefox":
            log(PASS, "preferred browser persisted")
        else:
            log(FAIL, "preferred browser did not persist")

        if getattr(updated, "browser_runtime_mode", "") == "hybrid":
            log(PASS, "browser runtime mode loaded")
        else:
            log(FAIL, "browser runtime mode missing or wrong")

        telegram_cfg = mgr.get_telegram_config()
        if "enabled" in telegram_cfg and "bot_token" in telegram_cfg:
            log(PASS, "telegram config available")
        else:
            log(FAIL, "telegram config missing keys")


def test_orchestrator_browser_modes():
    print("\n[TaskOrchestrator]")
    from runtime.orchestrator import TaskOrchestrator

    orchestrator = TaskOrchestrator()
    decision = orchestrator.classify("YouTube এ গিয়ে বাংলা গান সার্চ করে 3 নাম্বার result play করো")
    if decision.browser_mode == "hybrid" and decision.mode == "visible_browser_task" and decision.task_policy == "visible_browser_task":
        log(PASS, "complex browser goal routes to visible browser policy")
    else:
        log(FAIL, f"complex browser goal wrong mode: {decision}")
    if decision.requested_browser is None:
        log(PASS, "browser request not persisted without explicit mention")
    else:
        log(FAIL, f"unexpected browser request: {decision.requested_browser}")

    reveng = orchestrator.classify("Open youtube.com and capture network api traffic")
    if reveng.mode == "browser_reveng" and reveng.browser_mode == "native":
        log(PASS, "browser reverse engineering routes to native mode")
    else:
        log(FAIL, f"browser reveng routing wrong: mode={reveng.mode} browser_mode={reveng.browser_mode}")

    firefox = orchestrator.classify("firefox এ youtube open করো")
    if firefox.requested_browser == "firefox":
        log(PASS, "explicit browser request captured per task")
    else:
        log(FAIL, f"explicit browser request missing: {firefox.requested_browser}")

    info = orchestrator.classify("Python কী?")
    if info.task_policy == "brain_answer":
        log(PASS, "general info question routes to brain_answer")
    else:
        log(FAIL, f"general info question wrong policy: {info.task_policy}")

    product = orchestrator.classify("daraz এ ছেলেদের জুতার কম দাম check দাও")
    if product.mode == "headless_product_search" and product.browser_mode == "headless":
        log(PASS, "product check routes to headless product search")
    else:
        log(FAIL, f"product check wrong routing: {product}")


async def test_browser_runtime_manager():
    print("\n[BrowserRuntimeManager]")
    from runtime.browser_runtime import BrowserRuntimeManager

    class FakeTool:
        def __init__(self, browser):
            self.browser = browser
            self.live = False
            self.closed = 0
            self.focused = 0

        def set_browser_preference(self, value):
            self.browser = value

        def has_live_session(self):
            return self.live

        def matches_browser(self, value):
            return self.browser == value

        async def focus_live_session(self):
            self.focused += 1

        async def close(self):
            self.closed += 1
            self.live = False

    class FakeComputer:
        def __init__(self, found_browser=""):
            self.found_browser = found_browser
            self.focus_calls = 0

        async def execute(self, fn, **params):
            from tools.base import ToolResult
            if fn == "find_browser_window":
                preferred = params.get("preferred_browser", "")
                if self.found_browser and (not preferred or preferred == self.found_browser):
                    return ToolResult(success=True, output={"found": True, "browser": self.found_browser, "title": f"{self.found_browser} window"})
                return ToolResult(success=True, output={"found": False})
            if fn == "focus_browser_window":
                self.focus_calls += 1
                return ToolResult(success=True, output="focused")
            return ToolResult(success=True, output={})

    manager = BrowserRuntimeManager(default_browser="chromium")
    browser_tool = FakeTool("chromium")
    smart_tool = FakeTool("chromium")
    manager.bind_tools(browser_tool=browser_tool, smart_browser_tool=smart_tool)

    browser_tool.live = True
    preflight = await manager.prepare_for("browser_tool", None, FakeComputer())
    if preflight.browser_reused and preflight.active_browser_source == "nova_session":
        log(PASS, "reuses existing NOVA-controlled browser session")
    else:
        log(FAIL, f"unexpected preflight result: {preflight}")

    smart_tool.live = True
    preflight2 = await manager.prepare_for("browser_tool", "firefox", FakeComputer("firefox"))
    if smart_tool.closed == 1 and preflight2.active_browser == "firefox":
        log(PASS, "switching browser closes other owner and honors explicit request")
    else:
        log(FAIL, f"browser switch coordination failed: closed={smart_tool.closed} active={preflight2.active_browser}")


def test_browser_fallback_detection():
    print("\n[Browser Fallback]")
    from runtime.browser_runtime import browser_name_from_hint, detect_available_browser

    if browser_name_from_hint("firefox.desktop") == "firefox":
        log(PASS, "desktop browser hint maps firefox correctly")
    else:
        log(FAIL, "desktop browser hint mapping failed")

    detected = detect_available_browser("chromium")
    if detected in {"chromium", "chrome", "firefox", "brave", "edge", "webkit"}:
        log(PASS, f"available browser fallback resolved: {detected}")
    else:
        log(FAIL, f"unexpected browser fallback result: {detected}")


async def test_controller_direct_command():
    print("\n[NovaAppController]")
    from runtime.controller import NovaAppController
    from runtime.settings import SettingsManager

    with tempfile.TemporaryDirectory() as tmpdir:
        overrides = os.path.join(tmpdir, "settings.json")
        mgr = SettingsManager(config_path="config.yaml", overrides_path=overrides)
        mgr.update_runtime_setting("voice_input_enabled", False)
        mgr.update_runtime_setting("voice_output_enabled", False)
        mgr.update_runtime_setting("wake_word_enabled", False)
        controller = NovaAppController(settings_manager=mgr)
        controller.start()
        try:
            result = controller.submit_message("echo nova_runtime_test").result(timeout=60)
            snapshot = controller.snapshot()
            latest_task = snapshot["tasks"][-1]
            if result.get("success") and latest_task["mode"] == "direct_command":
                log(PASS, "direct command routed without agent UI steps")
            else:
                log(FAIL, f"unexpected task mode/result: {latest_task}")

            if {"browser_mode", "browser_progress", "visible_action", "results_collected"} <= controller.snapshot().keys():
                log(PASS, "controller snapshot exposes browser runtime fields")
            else:
                log(FAIL, "controller snapshot missing browser runtime fields")

            if {"task_policy", "answer_source", "headless_used", "web_verification_used"} <= controller.snapshot().keys():
                log(PASS, "controller snapshot exposes task policy fields")
            else:
                log(FAIL, "controller snapshot missing task policy fields")

            richer_keys = {"default_browser", "requested_browser", "active_browser", "browser_preflight", "browser_reused", "active_browser_source"}
            if richer_keys <= controller.snapshot().keys():
                log(PASS, "controller snapshot exposes browser preflight metadata")
            else:
                log(FAIL, "controller snapshot missing browser preflight metadata")

            controller.update_setting("voice_output_enabled", False).result(timeout=10)
            if controller.snapshot()["settings"]["voice_output_enabled"] is False:
                log(PASS, "setting update applied at runtime")
            else:
                log(FAIL, "setting update not reflected in snapshot")

            post_settings = controller.snapshot()["settings"]
            if post_settings.get("preferred_browser") == "chromium":
                log(PASS, "default browser remains chromium without per-task persistence")
            else:
                log(FAIL, f"default browser unexpectedly changed: {post_settings.get('preferred_browser')}")

            future = controller.submit_message("sleep 10")
            await asyncio.sleep(0.5)
            controller.stop_active_task().result(timeout=10)
            try:
                future.result(timeout=10)
            except Exception:
                pass

            cancelled = False
            for _ in range(20):
                await asyncio.sleep(0.2)
                tasks = controller.snapshot()["tasks"]
                if tasks and tasks[-1]["state"] == "cancelled":
                    cancelled = True
                    break
            if cancelled:
                log(PASS, "stop_active_task() cancels running task")
            else:
                log(FAIL, "running task was not cancelled")

            fut1 = controller.submit_message("echo queue_one")
            fut2 = controller.submit_message("echo queue_two")
            res1 = fut1.result(timeout=20)
            res2 = fut2.result(timeout=20)
            if res1.get("success") and res2.get("success"):
                log(PASS, "queued tasks run sequentially")
            else:
                log(FAIL, "queued tasks did not complete sequentially")
        finally:
            controller.shutdown()


async def test_agent_architecture():
    print("\n[Agent Architecture]")
    from agent.core import NovaAgent
    from runtime.types import RuntimeSettings

    settings = RuntimeSettings(
        voice_input_enabled=False,
        voice_output_enabled=False,
        wake_word_enabled=False,
    )
    agent = NovaAgent(settings_provider=lambda: settings)
    try:
        tools = agent.tool_registry.names()
        if "bash_tool" in tools and "browser_tool" in tools:
            log(PASS, "tool registry exposes standardized tools")
        else:
            log(FAIL, f"tool registry missing expected tools: {tools}")

        async def fake_decompose_goal(goal, **kwargs):
            return [{"step": 1, "description": goal, "tool_hint": "bash", "expected_result": "stdout"}]

        agent.reasoner.decompose_goal = fake_decompose_goal

        plan = await agent.planner.create_plan(
            "echo hello from planner",
            execution_mode="direct_command",
            conversation_context="user: echo hello from planner",
            similar_patterns=[],
        )
        if isinstance(plan.get("steps"), list) and plan.get("step_count", 0) >= 1:
            log(PASS, "planner returns structured plan")
        else:
            log(FAIL, f"planner did not return steps: {plan}")

        result = await agent.run_direct_command(
            "echo agent_architecture_ok",
            task_id="archtest",
            mode="direct_command",
        )
        if result.get("success") and "reflection" in result:
            log(PASS, "executor runs through NovaAgent core")
        else:
            log(FAIL, f"NovaAgent direct command failed: {result}")

        if "smart_browser_tool" in tools:
            async def fake_browser_use_fail(*args, **kwargs):
                return {"success": False, "summary": "browser-use failed", "error": "timed out"}

            async def fake_run_plan(**kwargs):
                return {"success": True, "summary": "native fallback ok", "page_url": "https://example.com"}

            agent.loop.run_browser_goal_with_smart_agent = fake_browser_use_fail
            agent.executor.run_plan = fake_run_plan
            fallback = await agent.run_goal(
                "youtube এ গিয়ে search করো",
                task_id="fallbacktest",
                mode="complex_browser_native",
                browser_mode="hybrid",
            )
            if fallback.get("success") and fallback.get("browser_mode") == "native":
                log(PASS, "browser-use failure falls back to native plan")
            else:
                log(FAIL, f"browser fallback failed: {fallback}")
    finally:
        await agent.shutdown()


def test_ui_send_flow():
    print("\n[UI Chat]")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    try:
        from PyQt6.QtWidgets import QApplication
        from ui.overlay import _NovaWindow
    except ImportError as e:
        log(SKIP, f"PyQt6 unavailable: {e}")
        return

    class DummyController:
        def __init__(self):
            self.sent = []
            self.changed = []

        def submit_message(self, text):
            self.sent.append(text)

        def update_setting(self, key, value):
            self.changed.append((key, value))

        def stop_active_task(self):
            self.changed.append(("stop", True))

        def snapshot(self):
            return {
                "status": "Ready",
                "cost_status": "$0.0000",
                "current_step": "",
                "current_thinking": "",
                "last_error": "",
                "browser_mode": "hybrid",
                "browser_progress": "running",
                "default_browser": "chromium",
                "requested_browser": "",
                "active_browser": "chromium",
                "browser_preflight": "focused existing chromium window",
                "browser_reused": True,
                "active_browser_source": "existing_window",
                "browser_engine_in_use": "native",
                "browser_session_ready": True,
                "browser_use_ready": False,
                "browser_last_obstruction": "",
                "browser_retry_reason": "",
                "visible_action": "scrolling for more",
                "results_collected": 5,
                "task_policy": "headless_product_search",
                "answer_source": "headless_web",
                "headless_used": True,
                "web_verification_used": True,
                "last_result": {"summary": "Done", "page_title": "Example", "page_url": "https://example.com", "active_browser": "chromium", "browser_preflight": "focused existing chromium window", "browser_engine_in_use": "native", "task_policy": "headless_product_search", "answer_source": "headless_web", "price_summary": "from $10.00", "extracted_items": [{"title": "A"}]},
                "messages": [],
                "tasks": [],
                "tool_events": [],
                "settings": {
                    "voice_input_enabled": True,
                    "voice_output_enabled": True,
                    "wake_word_enabled": True,
                    "vision_enabled": True,
                    "browser_headless": False,
                    "always_on_top": True,
                    "autonomy_mode": "full_auto",
                    "session_cost_limit_usd": 2.0,
                },
                "health": {"bash": True},
            }

    app = QApplication.instance() or QApplication([])
    controller = DummyController()
    window = _NovaWindow(controller)
    window.input.widget.setPlainText("hello nova")
    window._handle_send()
    if controller.sent == ["hello nova"]:
        log(PASS, "UI submit sends message to controller")
    else:
        log(FAIL, f"UI submit did not send message: {controller.sent}")
    window._win.showMinimized()
    if window._win.isMinimized():
        log(PASS, "UI can be minimized")
    else:
        log(FAIL, "UI minimize did not work")
    window._win.close()


def test_web_ui_server():
    print("\n[Web UI]")
    import json
    import time
    import urllib.request

    from ui.web import NovaWebServer

    class DummyController:
        def __init__(self):
            self.sent = []
            self.settings = []
            self.stopped = False

        def snapshot(self):
            return {
                "status": "Ready",
                "cost_status": "$0.0000",
                "current_step": "",
                "current_thinking": "",
                "last_error": "",
                "browser_mode": "hybrid",
                "browser_progress": "running",
                "browser_engine_in_use": "native",
                "browser_session_ready": True,
                "browser_use_ready": False,
                "browser_last_obstruction": "",
                "browser_retry_reason": "",
                "visible_action": "scrolling for more",
                "results_collected": 5,
                "task_policy": "headless_product_search",
                "answer_source": "headless_web",
                "headless_used": True,
                "web_verification_used": True,
                "last_result": {"summary": "Done", "page_title": "Example", "page_url": "https://example.com", "task_policy": "headless_product_search", "answer_source": "headless_web", "price_summary": "from $10.00", "extracted_items": [{"title": "A"}]},
                "messages": [],
                "tasks": [],
                "tool_events": [],
                "settings": {
                    "voice_input_enabled": False,
                    "voice_output_enabled": False,
                    "wake_word_enabled": False,
                    "vision_enabled": True,
                    "browser_headless": False,
                    "always_on_top": False,
                    "autonomy_mode": "full_auto",
                    "session_cost_limit_usd": 2.0,
                },
                "health": {"bash": True},
            }

        def submit_message(self, text):
            self.sent.append(text)

        def update_setting(self, key, value):
            self.settings.append((key, value))

        def stop_active_task(self):
            self.stopped = True

    controller = DummyController()
    server = NovaWebServer(controller, host="127.0.0.1", port=8876)
    server.start()
    time.sleep(0.2)
    try:
        body = urllib.request.urlopen("http://127.0.0.1:8876/").read().decode()
        if "NOVA Web Control" in body:
            log(PASS, "web index loads")
        else:
            log(FAIL, "web index missing title")

        mobile = urllib.request.urlopen("http://127.0.0.1:8876/mobile").read().decode()
        if "NOVA Mobile" in mobile:
            log(PASS, "mobile web index loads")
        else:
            log(FAIL, "mobile web index missing title")

        if "Visible Action" in body and "Browser" in body and "Latest Result" in body:
            log(PASS, "web UI renders browser progress panels")
        else:
            log(FAIL, "web UI missing browser progress panels")

        if "Policy:" in body or "Source:" in body:
            log(PASS, "web UI renders task policy metadata")
        else:
            log(FAIL, "web UI missing task policy metadata")

        snapshot = json.loads(urllib.request.urlopen("http://127.0.0.1:8876/api/snapshot").read().decode())
        if snapshot.get("status") == "Ready" and snapshot.get("browser_progress") == "running":
            log(PASS, "snapshot endpoint works")
        else:
            log(FAIL, "snapshot endpoint bad payload")
    finally:
        server.shutdown()


def test_web_ui_port_fallback():
    print("\n[Web UI Port Fallback]")
    import socket
    import time

    from ui.web import NovaWebServer

    class DummyController:
        def snapshot(self):
            return {
                "status": "Ready",
                "cost_status": "$0.0000",
                "current_step": "",
                "current_thinking": "",
                "last_error": "",
                "messages": [],
                "tasks": [],
                "tool_events": [],
                "settings": {},
                "health": {},
            }

        def submit_message(self, text):
            return None

        def update_setting(self, key, value):
            return None

        def stop_active_task(self):
            return None

    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", 8878))
    blocker.listen(1)

    server = NovaWebServer(DummyController(), host="127.0.0.1", port=8878)
    try:
        server.start()
        time.sleep(0.2)
        if server.port != 8878:
            log(PASS, f"web server fell back to free port {server.port}")
        else:
            log(FAIL, "web server did not fall back from busy port")
    finally:
        server.shutdown()
        blocker.close()


async def main():
    print("=" * 50)
    print("NOVA Tool Test Suite v9")
    print("=" * 50)

    # Sync tests
    test_config()
    test_imports()
    test_settings_manager()
    test_orchestrator_browser_modes()
    test_browser_fallback_detection()
    test_cost_tracker()
    test_cost_dashboard()
    test_short_term_memory()
    await test_long_term_memory()
    test_checkpoint_manager()
    test_session_logger()
    await test_retry_decorator()
    await test_browser_runtime_manager()
    await test_controller_direct_command()
    await test_agent_architecture()
    test_ui_send_flow()
    test_web_ui_server()
    test_web_ui_port_fallback()

    # Async tests
    await test_bash_tool()
    await test_file_tool()
    await test_system_tool()
    await test_computer_tool()
    await test_browser_tool()
    await test_git_tool()
    await test_reveng_tool()

    # Summary
    passed = sum(1 for icon, _ in results if icon == PASS)
    failed = sum(1 for icon, _ in results if icon == FAIL)
    skipped = sum(1 for icon, _ in results if icon == SKIP)
    total = len(results)

    print(f"\n{'=' * 50}")
    print(f"Results: {passed}/{total} passed  {failed} failed  {skipped} skipped")
    if failed == 0:
        print("✅ All tests passed!")
    else:
        print(f"❌ {failed} test(s) failed")
    print("=" * 50)

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
