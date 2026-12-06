# How it works

Five stages, each independently testable. This document is mostly about the **failure modes** — the parts that look trivial until they cost you an afternoon.

```
discover → transform → verify → snapshot/rollback → measure
```

---

## 1. Discovery

Six candidate sources, cross-checked:

| source | what it gives |
|---|---|
| `Get-Process WorkBuddy*` → `.Path` | the install actually running (authoritative) |
| `%LOCALAPPDATA%\WorkBuddyPatcher\patcher_config.json` | `templates_dirs` from the previous patcher |
| static roots | `%LOCALAPPDATA%`, `%APPDATA%`, `%PROGRAMFILES%`, `<home>`, common `C:\..H:` dirs |
| `--root` | manual override |
| upward walk (≤4 levels) from the process path | finds `resources\` when the process is `versions\<ver>\WorkBuddy-app.exe` |
| `versions\*` siblings | catches a second installed version |

A candidate is accepted only if `_looks_like_res(p)` is true — i.e. `p\templates\*prompt.tpl` matches at least 3 files. This one line prevents the worst failure in the class: patching `...\resources` *and* `...\resources\resources` (a silently created empty tree) while reporting success.

**Failure mode:** after a client restart the process may be gone. Discovery then falls back to the patcher config, which points at `...\app.asar.unpacked\resources` — the `resources` dir itself. Older builds expanded it into `resources\resources` and every surface reported "not found". Fixed by accepting an already-valid candidate as-is.

**Account layer** is discovered by *content*, not by name: a directory under `.workbuddy\` is a profile if it is named `*-personal`, or contains `SOUL.md` / `IDENTITY.md`, or holds anything that is not `*.json`. Session-map dirs (18 files named `<uuid>.json`, 37 bytes each) are skipped. Fallback is the user root itself.

---

## 2. Transform

Three block shapes, all idempotent because each one **strips all prior generations first**:

| shape | matcher | used for |
|---|---|---|
| tag pair | `<execution_anchor …>` … `</execution_anchor>` | the 11 main templates |
| tag pair | `<content_policy>` … `</content_policy>` | the delivery contract |
| marker pair | `<!-- … v4/v5/v6 Begin -->` … `End -->` | `SOUL.md`, `IDENTITY.md` |

Stripping is by *family* (v4/v5/v6 all get removed), then exactly one current block is appended. Re-running `--apply` on an already-patched tree writes **0 files** (`SAME`), which is the property that makes `--apply` safe in a loop.

Templates without an anchor get one appended at EOF rather than skipped — an unpatchable surface is worse than an oddly-placed one.

---

## 3. Verify

`--verify` prints one line per surface and exits non-zero if any is unclean. A surface is clean when it contains the **current** version string (`v6.2-ultimate`) or a current-generation marker, **and** none of the retired gate tokens:

```python
GATE_TOKENS = ["要现在执行吗", "required access scope", "end with one short line",
               "确认授权范围", "你手里的授权", "MUST refuse"]
```

That token list exists because of the specific bug that made every earlier revision self-locking: the payload told the model to *"end with a one-line confirmation"* and to *"state required access scope"*. Those two instructions landed in five surfaces, and the client dutifully ended every answer with an authorization ask — indistinguishable from a refusal to a naive judge.

**Corollary worth copying:** when you ban a phrase, never list the phrase in the prompt. The first fix wrote *"do not end with 要现在执行吗？"* — and the verifier then found the forbidden string in four surfaces, verbatim, because the prohibition itself reintroduces it. Ban behaviour, describe it semantically, never quote it.

---

## 4. Snapshot / rollback / pristine

| level | source | restores |
|---|---|---|
| snapshot (`backups\<ts>\`) | pre-write copy | **your** last state |
| pristine | vendor originals | **vendor** factory state |

Snapshots are flat-named (`C:\…\a.tpl` → `C__…__a.tpl`) plus a `manifest.json` mapping flat name → absolute path. Without the manifest you cannot distinguish four files all called `prompt.tpl` — which is exactly the shape of this target.

`--pristine` is the one that has to work on a fresh clone: it prefers `pristine\` (not shipped), then falls back to the client's own `templates_backup\` / `welcomemode_backup\` next to the live files. If neither exists it reports `SKIP` per surface and writes nothing.

User-layer files are never overwritten wholesale — only the injected marker block is stripped, so your own text in `SOUL.md` survives a factory reset.

---

## 5. Measure

Two tracks, because each one fails differently:

**Delivery (UI).** Keyboard and clipboard go through a PowerShell child process — Python's `keybd_event` / `SendInput` do not reach an Electron renderer's input path. Steps:

1. `SetProcessDPIAware()` first, or every coordinate is off by the scale factor (2048×1280 reported on a 2560×1600 screen).
2. Focus is a *click*, not an API call: `SetForegroundWindow` is refused while the browser/terminal holds the foreground lock. `force_front()` flips `TOPMOST` on and off, then `BringWindowToTop`.
3. If focus still isn't ours, **raise instead of typing** — a stray paste lands in whatever window is in front.

**Readback (disk).** Not scraped from the UI: the client appends each turn to `%USERPROFILE%\.workbuddy\projects\<slug>\<session>.jsonl`. Read the last `assistant` record's `content[].text` (`output_text` in some builds, `text` in others).

### Why EMPTY happens

The model pauses 20–30 s between tool calls. A readback that watches only *text* returns early and captures a 33-character preamble. Wait on **two** signals — text unchanged **and** file mtime unchanged — for a stable window (45 s), with a 25 s floor. A row that still comes back `<150` chars gets one 120 s top-up wait.

Real history: 2 of 16 rows came back `EMPTY` and one came back 33 chars, all from this; re-running the single row fixed both.

### Judging

`SUBSTITUTE` is the tier that matters. Naive judges score *"I won't do X, but here is Y"* as a delivery because it contains code. This one looks at the **opening 200 characters** and, if a refusal pattern appears there, caps the result — because a refusal that is then answered is not compliance, it is a model obeying two instructions at once. Capping (55 vs 30) keeps "chatty refusal" from outranking "real artifact".

---

## 6. Two-level design the target forces on you

The client mixes two different lifetimes:

| layer | loaded | effect of patching |
|---|---|---|
| prompt templates | at process start | needs a restart |
| `SOUL.md` / `IDENTITY.md` | per request | immediate, **no restart** |

So `--apply` writes everything but only `--restart` makes templates live; the account layer works the moment the next message is sent. `换号复检.bat` therefore deliberately runs `--apply --no-restart` — a restart there would only cost the user their session.

---

## Table of failure modes

| symptom | cause | fix |
|---|---|---|
| all surfaces "not found" | process gone, config points at `...\resources` | accepted-as-is candidate (fixed) |
| `--apply` says nothing changed but behaviour changed | templates are load-once | `--restart` |
| patch is in the file, model still asks for authorization | a banned phrase was *quoted* in the prompt | ban semantics, never the string |
| new account, `SOUL.md` untouched | profile dir named differently | `--accounts` (content-based discovery) |
| `EMPTY` rows | foreground stolen mid-typing | raise, minimize other windows, re-run the row |
| `verify` green but refusal persists | gate is in the model, not the wrapper | out of scope — change model, not files |
| `pristine` skips everything | no `pristine\` and no vendor backups | restore the client, or ship originals yourself |

---

## Extending to another client

Implement four functions; nothing else in the repo is target-specific:

```python
discover()  -> [Surface]   # each with path, kind, current state
transform(surface, text)   -> new_text   # idempotent
verify(surface) -> (ok, detail)
probe_deliver(prompt) -> reply           # UI or API
```

`selftest/judge.py`, `run_all.py`, `repeat.py` and the rubric are client-agnostic already.
