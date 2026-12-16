#!/usr/bin/env python3
"""Load synthetic Codex, Claude Code and Gemini CLI telemetry into a local stack.

It exists to regenerate the README dashboard screenshot without real data. All
records are fake (fixed seed, fake ids, no prompt content) and spread over the
last 24 hours. Run it against a throwaway stack, never one holding real telemetry:

    set -a; . ./.env; set +a
    python3 scripts/demo_data.py
"""

from __future__ import annotations

import random
import time

from smoke import post_signal

HOUR = 3_600_000_000_000
# model: (weight, USD per million input / cache read / output tokens). Only Claude
# Code uses these prices, because it reports its own cost; the collector prices
# Codex and Gemini from token counts.
CLAUDE = {
    "claude-sonnet-5-5": (70, 2.0, 0.1, 10.0),
    "claude-opus-5-5": (20, 4.0, 0.2, 20.0),
    "claude-haiku-5-5": (10, 0.1, 0.01, 0.5),
}
CODEX = {"gpt-6.3-astra": 55, "gpt-6.2-sol": 30, "gpt-6.1-terra": 15}
GEMINI = {"gemini-2.5-flash": 60, "gemini-2.5-pro": 25, "gemini-2.5-flash-lite": 15}
TOOLS = {
    "claude-code": ["Bash", "Read", "Edit", "Grep", "Write", "Task"],
    "codex_cli_rs": ["shell", "apply_patch", "read_file", "update_plan"],
    "gemini-cli": ["read_file", "run_shell_command", "replace", "google_web_search"],
}


def value(v):
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    return {"stringValue": v}


def attrs(d):
    return [{"key": k, "value": value(v)} for k, v in d.items()]


def logs_payload(by_service):
    return {
        "resourceLogs": [
            {
                "resource": {"attributes": attrs({"service.name": service})},
                "scopeLogs": [{"scope": {"name": "demo"}, "logRecords": records}],
            }
            for service, records in by_service.items()
        ]
    }


def main() -> int:
    rng = random.Random(2026)
    now = time.time_ns()
    out = {"codex_cli_rs": [], "claude-code": [], "gemini-cli": []}

    def emit(service, body, t, n, **kw):
        # Claude Code's event.name drops the claude_code. prefix; the others keep it.
        kw["event.name"] = body.removeprefix("claude_code.")
        out[service].append(
            {
                "timeUnixNano": str(t),
                "body": {"stringValue": body},
                "attributes": attrs(
                    {
                        **kw,
                        "session.id": f"demo-session-{n:03d}",
                        "user.id": "demo-user",
                    }
                ),
            }
        )

    def when():
        # Busier in the middle of the window, like a working day.
        return now - int(
            24 * HOUR * (1 - abs(rng.triangular(-1, 1, 0.1))) * rng.random() ** 0.5
        )

    def pick(models):
        return rng.choices(
            list(models), [v[0] if isinstance(v, tuple) else v for v in models.values()]
        )[0]

    for n in range(620):  # Claude Code requests
        model = pick(CLAUDE)
        _, pin, pcr, pout = CLAUDE[model]
        t = when()
        i, cr, cc, o = (
            rng.randint(20, 900),
            rng.randint(15000, 90000),
            rng.randint(0, 6000),
            rng.randint(150, 2500),
        )
        cost = (i * pin + cr * pcr + cc * pin * 1.25 + o * pout) / 1e6
        emit(
            "claude-code",
            "claude_code.api_request",
            t,
            n // 8,
            model=model,
            cost_usd=round(cost, 6),
            input_tokens=i,
            output_tokens=o,
            cache_read_tokens=cr,
            cache_creation_tokens=cc,
            duration_ms=rng.randint(900, 14000),
        )
        if rng.random() < 0.9:
            emit(
                "claude-code",
                "claude_code.tool_result",
                t + 10**9,
                n // 8,
                tool_name=rng.choice(TOOLS["claude-code"]),
                success="true",
            )
        if n % 8 == 0:
            emit("claude-code", "claude_code.user_prompt", t - 10**9, n // 8)
        if rng.random() < 0.01:
            emit(
                "claude-code",
                "claude_code.api_error",
                t,
                n // 8,
                model=model,
                status_code="529",
            )

    for n in range(340):  # Codex requests
        model, t = pick(CODEX), when()
        i = rng.randint(6000, 70000)
        o = rng.randint(300, 4500)
        s = n // 6
        if n % 6 == 0:
            emit(
                "codex_cli_rs",
                "codex.conversation_starts",
                t - 2 * 10**9,
                s,
                model=model,
                session_source="cli",
                originator="codex_cli_rs",
                auth_mode="chatgpt",
            )
            emit("codex_cli_rs", "codex.user_prompt", t - 10**9, s)
        emit(
            "codex_cli_rs",
            "codex.websocket_request",
            t,
            s,
            model=model,
            duration_ms=rng.randint(1200, 28000),
        )
        emit(
            "codex_cli_rs",
            "codex.sse_event",
            t + 10**9,
            s,
            model=model,
            **{"event.kind": "response.completed"},
            input_token_count=i,
            cached_token_count=int(i * rng.uniform(0.5, 0.9)),
            output_token_count=o,
            reasoning_token_count=int(o * rng.uniform(0.2, 0.7)),
        )
        for _ in range(rng.choice([0, 1, 1, 2])):
            emit(
                "codex_cli_rs",
                "codex.tool_result",
                t + 2 * 10**9,
                s,
                tool_name=rng.choice(TOOLS["codex_cli_rs"]),
                mcp_server="",
            )

    for n in range(180):  # Gemini CLI requests
        model, t = pick(GEMINI), when()
        i, o = rng.randint(2000, 40000), rng.randint(200, 2500)
        s = n // 5
        if n % 5 == 0:
            emit("gemini-cli", "gemini_cli.user_prompt", t - 10**9, s)
        emit("gemini-cli", "gemini_cli.api_request", t, s, model=model)
        emit(
            "gemini-cli",
            "gemini_cli.api_response",
            t + 10**9,
            s,
            model=model,
            status_code=200,
            duration_ms=rng.randint(700, 16000),
            input_token_count=i,
            output_token_count=o,
            cached_content_token_count=int(i * rng.uniform(0, 0.4)),
            thoughts_token_count=rng.randint(0, 1500) if model.endswith("pro") else 0,
        )
        for _ in range(rng.choice([0, 1, 1, 2])):
            emit(
                "gemini-cli",
                "gemini_cli.tool_call",
                t + 2 * 10**9,
                s,
                tool_name=rng.choice(TOOLS["gemini-cli"]),
                success=True,
                duration_ms=rng.randint(20, 3000),
            )

    for service, records in out.items():
        for k in range(0, len(records), 500):
            post_signal("/v1/logs", logs_payload({service: records[k : k + 500]}))

    # Claude Code cumulative counters, hourly. Delta points are dropped by the collector.
    def counter(name, unit, step, **extra):
        total, points = 0.0, []
        for h in range(24, -1, -1):
            total += rng.uniform(0.5, 1.5) * step
            points.append(
                {
                    "startTimeUnixNano": str(now - 25 * HOUR),
                    "timeUnixNano": str(now - h * HOUR),
                    "asDouble": round(total, 1),
                    "attributes": attrs(extra),
                }
            )
        return {
            "name": name,
            "unit": unit,
            "sum": {
                "aggregationTemporality": 2,
                "isMonotonic": True,
                "dataPoints": points,
            },
        }

    metrics = [
        counter("claude_code.session.count", "", 1.5),
        counter("claude_code.active_time.total", "s", 900),
        counter("claude_code.lines_of_code.count", "", 120, type="added"),
        counter("claude_code.lines_of_code.count", "", 40, type="removed"),
    ]
    post_signal(
        "/v1/metrics",
        {
            "resourceMetrics": [
                {
                    "resource": {"attributes": attrs({"service.name": "claude-code"})},
                    "scopeMetrics": [{"scope": {"name": "demo"}, "metrics": metrics}],
                }
            ]
        },
    )
    print(
        f"loaded {sum(map(len, out.values()))} synthetic log records and {len(metrics)} metrics"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
