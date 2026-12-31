# Vision

Open Defense is an open-source desktop app that protects your intellectual property from your own
coding agents. It shows what each agent can read, what it sends out, and what it was told to do.

Experimental build. Do not rely on it for protection yet. Market facts were checked on 2026-12-31.

## Problem

A coding agent runs with your user account. It can read your source code, keys and private documents,
and it can send them out. It also follows instructions from files that other people wrote: skills, MCP
servers, plugins, hooks and web pages. Most developers use more than one agent, and each agent has its
own settings, logs and sandbox. No single place shows the full picture.

## Who it is for

A developer or a small team on a Mac that uses two or more coding agents on private code. Company fleet
management is not the target.

## What it does

### 1. Contain (optional, for each agent)

Start an agent inside an OS sandbox, built on
[sandbox-runtime](https://github.com/anthropics/sandbox-runtime) (srt). The project folder is open.
The rest of the home folder, keys and other projects are closed. If the sandbox cannot start, the agent
does not start.

### 2. Observe

Record each network request that the proxy of a contained agent can see: time, session, destination, method, path, size and
decision. Read HTTPS content where the agent accepts our certificate, and look for secrets and private
code. Where content cannot be read, say so.

### 3. Review

Scan MCP servers, skills, plugins, hooks, instruction files and session transcripts. Fixed rules run
first, on the device. Then, if the user turns it on, a different AI agent reviews the results and the
transcript. For example, Codex reviews a Claude Code session.

## Honest limits

The app must show these limits to the user. It must not hide them.

- **We cannot promise a complete network record.** For a contained agent, the app shows each gap. For an agent
  that runs outside the sandbox, it can only read settings and transcripts.
- **The model provider sees what the agent reads.** The sandbox can close files. It cannot make an open
  file private from the model.
- **An allowed domain is still a way out.** Data can leave through GitHub or through the model API with
  an attacker's key ([example](https://embracethered.com/blog/posts/2025/claude-abusing-network-access-and-anthropic-api-for-data-exfiltration/)).
  Rules must check the request and the account, not only the domain.
- **A private-home login is weaker.** The agent can read and send its own token.
  The preferred login keeps the credential outside the sandbox and gives the
  agent a placeholder. Only the allowed HTTPS host receives the credential.
- **DNS lookups can leak data.** On macOS, a contained agent can still look up names through the system.
  This traffic does not pass through our proxy. We must close this path or show it as an open risk.
- **Content checks can be evaded.** Encoded or split data can pass a scanner. Containment is the
  protection. Detection is a help.
- **AI review can be wrong or tricked.** The reviewer reads hostile text. Its result is advice.
- **AI review also shares data.** A cloud reviewer receives the transcript. It is off by default, secrets
  are removed first, and the user sees what will be sent.
- **Code can attack later.** An agent can write a script that you run outside the sandbox. Package scripts, a
  Makefile and CI files stay writable. Read the diff before you run or commit it.
- **A contained agent cannot commit.** Git runs programs that a repository's settings name. A list of dangerous
  git files would always miss one, so every `.git` in the project is read-only. The user commits outside.

## Why build it

The parts exist, and one small project already joins them on macOS:
[Secure Agent](https://github.com/cavi-ai/secure-agent) (MIT, one main author, started August 2026). It
has a menu bar app, a daemon, a sandbox option, an HTTPS proxy, an MCP check and a transcript scan for
secrets. We found no project that asks a different agent to review transcripts, skills and findings for
security.

| Project | Contain | Observe | Review | Difference from Open Defense |
|---|---|---|---|---|
| [Secure Agent](https://github.com/cavi-ai/secure-agent) | yes, optional | routed traffic | partial | Closest. Monitors by default, looks for credentials. Has optional local-model analysis, but we saw no review by a second coding agent |
| [Flowlight](https://github.com/xinbetween/flowlight) | no | yes | partial | Strong macOS network monitor. States that it is not a sandbox |
| [nono](https://github.com/nolabs-ai/nono) | yes | yes | signatures | Strong CLI. We saw no content scan or AI review |
| [Pipelock](https://github.com/pipelab-org/pipelock) | partial | yes | MCP traffic | Proxy first |
| [Greywall](https://github.com/GreyhavenHQ/greywall) | yes | yes, web dashboard | no | No scan |
| [OpenMoat](https://github.com/crocodile-labs/openmoat) | yes | yes | partial | Fixed rules only |
| [sandbox-ai](https://github.com/c0decave/sandbox-ai) | yes | yes | partial | Desktop app, but macOS needs a Podman VM |
| [Aegis](https://github.com/antropos17/Aegis) | partial | partial | partial | Windows first. Watches, does not block automatically |
| [Unalome](https://github.com/unalome-ai/unalome-firewall) | no | partial | yes | No sandbox. No push since March 2026 |
| [Snyk Agent Scan](https://github.com/snyk/agent-scan) | no | no | yes | Needs a Snyk token |
| [SkillSpector](https://github.com/NVIDIA/SkillSpector) | no | no | skills | Scanner only |

We read the README files. We did not run these tools.

**Main reason to build:** no tool we found combines these three things:

1. **Cross-agent review.** A different agent reads what the first agent did and what it was told to do.
2. **Private code, not only credentials.** The user marks private files, and the app reports when their
   content leaves the device.
3. **Proof of coverage.** Each session shows what was enforced, what was only observed and what is unknown.

**Main reason not to build:** sandboxes, proxies and scanners are crowded, and agent vendors add their own
protection. A new sandbox engine is not a reason for this product to exist.

**Decision (2026-12-31):** build our own app in [Blood](https://github.com/anomalyco/blood). Secure Agent
is a reference to compare with, not a base.

## Principles

1. **Local first.** No account. No telemetry. Data leaves the device only when the user turns that on.
2. **Fail closed.** If a check cannot run in a contained session, the action is denied.
3. **Do not claim more than we measure.** Each event says how it was seen: enforced, observed or unknown.
4. **Do not become a new leak.** Store metadata and redacted findings, not full request bodies.
5. **Reuse engines.** Write our own only when no maintained one is good enough.
6. **Easy to use every day.** If developers turn it off, it protects nothing.

## First release

Included:

- macOS on Apple silicon: desktop app, CLI and background daemon
- Contained Claude Code and Codex command-line sessions
- Live request timeline with allow, deny and ask
- Local scan of MCP settings, skills, plugins, hooks and transcripts for both agents
- Peer review in both directions between Claude Code and Codex, off by default
- An escape test that the user can run

Not included:

- Desktop agent apps. They need a separate macOS virtual machine with its own login and Keychain.
- Network monitoring of agents outside the sandbox. It needs an Apple system extension
- Linux and Windows
- A cloud service, team console or fleet management
- Starting an unknown MCP server to scan it

## The first release is good when

- The escape test passes: a contained agent cannot read a planted key, the login Keychain or another
  project, and cannot connect to a host that is not allowed.
- Each connection attempt in the test appears in the timeline, or was blocked by the OS. The DNS result
  is shown separately.
- A planted malicious skill, MCP setting and hook are each reported.
- A planted secret, and a part of a file marked as private, are reported when they are sent to an allowed
  host and the content is readable. Traffic to the user's own model provider is shown separately.
- Claude Code and Codex can each complete a normal coding task while contained.
