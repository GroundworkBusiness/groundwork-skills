# Models and efforts

How the orchestrator learns which models and efforts it can run, offers them in the settings views
and the plan, proposes a route for each agent, and handles a saved pick that today's listing lacks.
Read this file before planning a run and before rendering the `roles` view. Commands here are
written relative to the skill folder: run each by the absolute path the host SOP
gives.

## Contents

- No model list ships
- Where the offer comes from
- Reading the CLI listings
- Offering models in the settings views
- Proposing a route per agent
- A saved pick today's listing lacks
- A pick that fails at the spawn
- Where picks persist

## No model list ships

The skill names no model and no effort. [models.json](../config/models.json) ships roles, tiers and
`null` cells, and every model and effort the orchestrator offers is read live at plan time, from the
host and from each CLI it can reach. A listing is read for the plan in hand and then discarded: the
orchestrator keeps no copy between runs. The only model values that persist are the picks the user
saves (see "Where picks persist").

## Where the offer comes from

Two sources, both read at plan time:

1. **The native spawn tool.** The orchestrator sees its own spawn tool's schema in context. Read the
   models and efforts that schema offers: an enum on a parameter, a list in the tool's description,
   or a set of tier names. Record nothing, since the schema is in context on every turn. The host
   SOP, [host.md](host.md), says where its spawn names them, and says when the spawn takes no model
   or no effort per agent; a per-agent pick it cannot carry runs as a CLI process of the same
   harness. Only the orchestrator holds this schema, so the orchestrator reads it.
2. **Each reachable CLI's listing**, through `xrun.py models`, next.

## Reading the CLI listings

```text
python3 scripts/xrun.py models [--harness H]
```

Run it by the path the host SOP gives. It reads the listing of each harness this skill's models file
carries under `providers`, or of `H` alone, live on every call. It makes no model call, and each
listing takes a fraction of a second to about two seconds. It prints one entry per harness:

| Field | Meaning |
|---|---|
| `harness` | The harness key. |
| `source` | The command run or the file read. |
| `fetched_at` | When that source was last refreshed, where the source records it. |
| `models` | One entry per model: `id`, `label`, `efforts` and `default_effort`. A harness with no list carries the reason in its place: the CLI is not installed, its listing failed, or it has no listing command. |

- **Efforts are whatever the listing returns.** The skill fixes no effort vocabulary: every effort
  name an entry lists passes through as listed, and
  [config.schema.json](../schemas/config.schema.json) types `effort` as a free string. Offer each
  model only the efforts its own entry lists.
- **The listing leaves out what the CLI hides.** `xrun.py` keeps only the models a CLI marks as
  visible, so every entry is one to offer.
- **Show where each list came from.** Put `source`, and the age that `fetched_at` gives, beside each
  harness's list, so a cached or fallback listing reads as one.
- **A harness with no listing command** is offered through the native spawn's own values where this
  host is that harness, and as a free-text field elsewhere.
- **How a pick is stored and passed** is the harness's business: where a harness carries the effort
  inside the model identifier, or a native spawn takes a tier name in place of a model, the host
  SOP says how the model and effort controls map to the stored values. `xrun.py launch` passes a
  pick in the form its harness takes.

## Offering models in the settings views

The `roles` view in [widgets.md](widgets.md) offers, for each tier on each harness this skill's
models file carries:

- **A model control:** `host default`, which stores `null`, then every model today's listing gives
  for that harness, each with its `label`. Where this host is that harness, the native spawn's own
  values are offered too, marked `native` where the listing lacks them.
- **An effort control:** `host default`, which stores `null`, then every effort the chosen model's
  entry lists, with its `default_effort` marked. A model from a CLI listing offers every effort its
  entry lists, whatever this host's native spawn takes: a per-agent effort the native spawn cannot
  carry runs as a CLI process of that harness ("Native or CLI, per agent", below). For a choice
  that runs on this host's native spawn (`host default`, or a value only the native spawn offers),
  when that spawn sets effort per session and never per agent, the control holds `host default`
  alone, tagged `session only`.
- **In place of a list:** the reason and a free-text field, for a harness that is not installed or
  whose listing failed; `no listing` and a free-text field for a harness whose CLI has no listing
  command, unless this host is that harness and its native spawn supplies the values.

A role's saved pick on a harness is the model and effort behind the role's tier there,
`providers.<harness>.<tier>`. A label or version shown beside a model is filled at render time and
never stored; a save stores the value as the harness takes it, through `ao.py config set`
([config.md](config.md)).

## Proposing a route per agent

A route names the harness, the model and the effort an agent runs on, written
`harness:model@effort`; a pick left at the host default leaves out the part it does not set. At
planning, give each agent the first of these that applies:

1. **The user's pick**, named in the chat for this agent, its role or the whole run. Source
   `your pick` (`user_pick`). A pick on a harness that `routing.enabled` switches off shows
   `switched off` on the row, and the user's go decides.
2. **The role's saved pick on this host's harness**, when today's listing, or the native spawn's
   schema, holds it. Source `saved`.
3. **The host default:** this host's native spawn with the model and effort left out. Source
   `host default` (`host_default`).

**Another route where the slice calls for one.** Propose a route on another harness, or another
model on this one, where the slice gains from it: a reviewer on a different model from the builder
whose work it reviews, a quick mechanical sweep on a fast model, or a quota offload the user
asked for. To choose the harness, walk `routing.provider_order` and skip each harness that
`routing.enabled` switches off, that this skill's models file does not carry, or whose listing
failed. On the harness chosen, take the role's saved pick when today's listing holds it, else name a
listed model and say why in the chat beside the plan. Source `proposed`. The same walk, with the
failed route left out, gives the next route when a run fails mechanically and the orchestrator
proposes one relaunch.

**Native or CLI, per agent.** An agent runs native when this host's own spawn carries its route:
the route's harness is this host's, and the native spawn takes that model and effort per agent. It
runs as a CLI process otherwise, one process of the route's harness through `xrun.py launch`, which
launches only a harness this skill's models file carries. The host SOP names what its native spawn
carries. A CLI process needs macOS or Linux, or WSL on Windows, and a CLI signed in with a login it
stores itself ([protocol.md](protocol.md), "An agent run as a CLI process"); where the process
route cannot run, offer only the routes the native spawn carries.

**Record each route on the agent's roster row as you plan it**, so the plan view can be rebuilt
after the chat compacts ([protocol.md](protocol.md), "The roster row"): `route` and `effort`;
`route_source`, one of `user_pick`, `proposed`, `saved` and `host_default`; `route_note`, the one
line the plan shows beneath the route, where there is one; and `quota`, the account the route
spends, in words. A native agent spends this host's account; a CLI agent spends its harness's
account, whatever the model's vendor.

The plan view shows each agent's route, its source, `native` or `cli`, and its quota account
([widgets.md](widgets.md)); the user's go covers every route in it.

## A saved pick today's listing lacks

When a role's saved pick on a harness is missing from today's listing, or from the native spawn's
schema for this host's harness, the plan view marks that agent's route
`stale: not listed by HARNESS today`, with `HARNESS` the harness key, and the `roles` view marks the
same cell. Never substitute on your own: propose the nearest listed model in the plan, with source
`proposed`, and let the user's go decide. On the agent's roster row, `route` keeps the saved pick
with `route_stale` true and `proposed_route` holds the replacement, written
`harness:model@effort`; once the user's go decides, set `route` and `effort` to the choice, with
`route_source` `proposed` when the replacement wins, `route_stale` to false and `proposed_route` to
null. A CLI may run a different model in place of a missing one
without saying so, or refuse the spawn; the host SOP says which its harness does, so a stale pick
always reaches the user before any spawn.

A pick on a harness with no listing is never marked stale, since nothing lists that harness; the
spawn or the launch is its check. That covers a full model name the host SOP sends to its CLI
because the native spawn's schema lacks it.

## A pick that fails at the spawn

There is no pre-spawn validator. A pick comes from the listing shown in the plan, and a pick that
still fails is caught at the spawn or the launch: the native spawn returns an error, and
`xrun.py result` names the failure. Where the host SOP says its harness refuses an unknown model, or
a model and effort that conflict, before any turn, that refusal costs nothing. Correct the pick from
today's listing and show the plan again before spawning.

## Where picks persist

Picks persist in the user layer's models file,
`${XDG_CONFIG_HOME:-~/.config}/agent-orchestrate/models.json`, written through
`python3 scripts/ao.py config set --layer user`. The `roles` view saves there unless the user
chooses `This project`, which writes `<project root>/.agent-orchestrate/models.json`. A route
proposed for one run stays in that run; it is saved only when the user asks to keep it.

The settings folder is called `agent-orchestrate`, or `.agent-orchestrate` in a project, not
`delegate`. A pick for a harness this skill's models file does not carry stays in the file unused
here, and `config set` in this skill accepts only the harnesses it carries. The file holds picks
only: discovery keeps no listing cache.

## Related

- [config.md](config.md): the `providers` tiers a pick is saved into, the `routing` keys, and
  `config set`.
- [widgets.md](widgets.md): the `roles` view that offers the listings, and the plan view that shows
  each route, its source and a stale pick.
- [xrun.py](../scripts/xrun.py): `models`, which reads each CLI's listing, and `launch`, which runs
  a CLI route.
- [ao.py](../scripts/ao.py): `config`, which gives each role's tier and saved pick, and `config set`,
  which saves a pick.
- [config.schema.json](../schemas/config.schema.json): `model` and `effort` as free strings, and the
  `routing` keys.
- [protocol.md](protocol.md): the `harness`, `transport` and `route` fields on a task and a roster
  row.
- [host.md](host.md): what this host's native spawn takes for a model and an effort, and how a pick
  on its harness is stored and passed.
