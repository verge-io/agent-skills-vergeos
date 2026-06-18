# VergeOS Agent Skills

An AI-powered technical support agent for [VergeOS](https://verge.io), a
hyperconverged virtualization platform. Ships as a **Claude Code plugin** and as
**OpenAI Codex CLI** artifacts from a single source of skills.

## What's Included

- **Expert Agent** — a specialized support agent with VergeOS knowledge hierarchy, response standards, and escalation workflows
- **6 Skills** — diagnostics (with PII scrubbing), quick resolution, concept explanation, infrastructure management (`vrg` CLI), and training
- **VergeOS Docs MCP** — real-time access to official VergeOS documentation (public, no API key)

## Install

Pick your tool — each link jumps straight to its steps:

| Tool | Best for | Install |
|------|----------|---------|
| **Claude Code** | Full capabilities — diagnostics, `vrg` CLI, the expert agent | [→ Claude Code](#claude-code) |
| **Codex CLI** | Terminal support and training | [→ Codex CLI](#codex-cli) |

No API token is required — the VergeOS Docs MCP server is public.

### Claude Code

Add the Verge.io marketplace, then install the `vergeos` plugin:

```bash
claude plugin marketplace add verge-io/vergeos-agent-skills
claude plugin install vergeos@verge-io
```

Or from inside an interactive Claude Code session:

```
/plugin marketplace add verge-io/vergeos-agent-skills
/plugin install vergeos@verge-io
```

The plugin bundles its own `.mcp.json`, so the VergeOS Docs MCP server connects
automatically — no extra setup. (Local checkout for development: `claude plugin
marketplace add /path/to/vergeos-agent-skills`.)

### Codex CLI

Codex has no plugin/marketplace manifest, so it loads loose artifacts:

```bash
# 1. Skills — symlink (or copy) this repo's .codex/skills into your Codex skills dir
ln -s "$(pwd)/.codex/skills"/* ~/.codex/skills/

# 2. VergeOS Docs MCP — merge .codex/config.toml into ~/.codex/config.toml, or:
codex mcp add vergeos-docs --url https://docs.verge.io/~gitbook/mcp
```

`AGENTS.md` (the expert role, knowledge hierarchy, and response standards) is read
automatically when Codex runs in this directory. Available on Codex: `resolve`,
`explain`, `vrg`, `teach-me`, `quiz-me`.

> **Not available on Codex:** the `diag` parallel diagnostic-bundle analysis relies
> on subagent fan-out, which Codex doesn't support. Use the Claude Code plugin for
> diagnostic bundles.

## Available Skills

| Skill | Description |
|-------|-------------|
| `/vergeos:resolve [issue]` | Quick pattern-matching resolution for common issues |
| `/vergeos:explain [topic]` | Explain VergeOS concepts |
| `/vergeos:diag [path]` | Analyze diagnostic bundles with 5 parallel subagents (Claude Code) |
| `/vergeos:vrg` | Manage VergeOS infrastructure with the `vrg` CLI |
| `/vergeos:teach-me [module]` | Structured training content |
| `/vergeos:quiz-me [module]` | Interactive training quizzes |

> Skill commands are namespaced `/vergeos:<skill>` in Claude Code. On Codex,
> invoke them by name (e.g. `resolve`) or in natural language.

## Setup & Usage

### VergeOS Docs MCP

Every install path uses the public **VergeOS Docs MCP** server
(`https://docs.verge.io/~gitbook/mcp`) for real-time access to official
documentation. No token or sign-in is required. The Claude Code plugin wires it up
automatically via its bundled `.mcp.json`; Codex adds it manually (see the Codex
section above). For other clients, see
**[Connect via MCP](https://docs.verge.io/connect-via-mcp)**.

### Diagnostic Bundle Analysis

The `diag` skill analyzes extracted VergeOS diagnostic bundles using 5 parallel
analysis agents covering storage, network, hardware, Linux system health, and
container services. As its mandatory first step, the skill copies the bundle and
scrubs PII (customer domains, emails, login IPs, session tokens, public IPs) from
the copy before anything is read — the original bundle is left untouched.

```bash
# Extract the bundle
tar -xzf [SYSTEMNAME]_diags_[DATE]_[TIME].tar.gz

# Run analysis (Claude Code)
/vergeos:diag /path/to/extracted/bundle
```

### Training

Learn VergeOS concepts with structured modules:

```bash
/vergeos:teach-me fundamentals    # Platform architecture
/vergeos:teach-me vms             # Virtual machines
/vergeos:teach-me networking      # Network configuration
/vergeos:quiz-me fundamentals     # Test your knowledge
```

## Version Scope

All documentation and troubleshooting guidance applies to **VergeOS 26.0 and later**.
