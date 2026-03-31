# NOVA vNext Architecture

## Overview

NOVA now runs through a dedicated agent layer that separates planning, execution,
memory, tools, and task tracking while preserving the existing UI, browser,
voice, and controller flows.

## Text Diagram

```text
User / UI / Telegram / Voice
          |
          v
   NovaAppController
          |
          v
       NovaAgent
   +------+------+------+------+
   | Planner | Executor | Memory|
   | ToolReg | TaskMgr  | Loop  |
   +------+------+------+------+
          |
          v
      Registered Tools
 bash / browser / computer / file / system / git / reveng
```

## Data Flow

```text
Goal
 -> Planner.create_plan()
 -> Executor.run_plan()
 -> NOVALoop think -> act -> observe -> verify
 -> MemoryManager updates context and checkpoints
 -> Planner.reflect()
 -> Runtime/UI snapshot update
```

## Key Design Rules

- `agent/` owns the high-level autonomous architecture.
- `core/loop.py` remains the execution engine.
- `runtime/controller.py` owns app/runtime orchestration only.
- `tools/` stay modular and independently executable.
- Memory is unified through `MemoryManager` instead of being scattered.
