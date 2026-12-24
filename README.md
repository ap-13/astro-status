# astro-status

Checks whether the online services astronomers depend on are answering real queries, and saves the results as JSON. It is being built for a status page on [atharvapatil.xyz](https://atharvapatil.xyz), to answer one question: can I cross-match right now, and if not, what do I use instead?

It is a fixed script, built with AI help. No AI runs when it checks.

**Regular checks are off,** on GitHub and on the laptop, until 5 January 2027 at the earliest.

**If you run one of these services** and want this changed or stopped, please [open an issue](https://github.com/ap-13/astro-status/issues). We'll stop checking at once. The checker identifies itself with this repository's address.

## What a check is

One tiny query with a known answer, usually one row. A check passes only if the right answer comes back. A page that loads, or an error that repeats the question, doesn't count.

- **Simple query** and **cross-match** are separate, because one can work while the other fails. A cross-match test uploads a single position.
- The objects rotate between five quasars and blazars, which don't move across the sky, and the search radius changes slightly each time, so a stored answer can't hide a broken database.
- Each result records where it was run from. If one place gets an answer and another doesn't, the board says so.

## How often

These limits count requests from every place that checks, added together.

| | At most |
| --- | --- |
| Simple query | once an hour |
| Mirrors | every 3 hours |
| Cross-match | twice a day |
| ESA Gaia | one request an hour of any kind |
| Services that don't say whether scripts are welcome | 4 checks a day |
| Something that stays down | less and less often, down to every 3 hours |
| A service that limits us (HTTP 403 or 429) | nothing for a day, from anywhere |

Services run by the same people share a queue, and a queue sends one request at a time. Redirects are never followed, so a check can't end up at a service that isn't on the list.

## Three groups

- **a. Has an official status page or notice.** The board shows that first, then our own check if there is one: CDS's X-Match, VizieR, TAPVizieR, SIMBAD, Sesame, Aladin/HiPS, arXiv, SciX (formerly ADS), CADC.
- **b. Documents an API for scripts.** Checked at the rates above: ESA Gaia, Gaia@AIP, GAVO, MAST, IRSA, Astro Data Lab. NED also documents one, but isn't checked.
- **c. Says nothing we could find about automated use, or asks scripts to stay out.** SDSS, at most 4 checks a day. Gaia@ARI, not checked.

**Not checked by us:** CDS's own servers, while CDS recovers from its incident. The board shows CDS's notice instead, which someone has to read and copy into `services.json`, because nothing here contacts CDS. The mirrors run by others are checked. CADC, which publishes its own status page. NED, which asks people running automated checks to get in touch first. Gaia@ARI, whose robots.txt closes its query pages to automated clients. SciX (formerly ADS), which needs a personal token.

## Off switches

`switches.json` has one line per service. `true` means it may be checked. Anything else, or a missing line, means it is never contacted. To stop checking a service, change its line to `false` and commit; the next run obeys it. To stop everything at once, turn off the workflow under **Actions → Check services → Disable workflow**.

CADC has no test query at all, so its switch can't start one.

## States

| State | Meaning |
| --- | --- |
| `working` | The last check gave the right answer |
| `slow` | Two in a row took 10 seconds or more |
| `intermittent` | In the last 8 checks, at least two worked, at least two failed, and it changed back and forth |
| `queries_fail` | Two in a row got an error, an "unavailable" page or a wrong answer from the service itself, or, from somewhere other than GitHub, no answer |
| `unreachable` | Two in a row couldn't connect, at least one of them from somewhere other than GitHub. That isn't proof that it's down |
| `unavailable` | Its official notice says it's down, and our check doesn't show otherwise |
| `unclear` | GitHub couldn't connect, timed out, or got a 403 or 429, and nowhere else has confirmed a fault. Services often limit cloud addresses |
| `limiting` | It is limiting our checker somewhere other than GitHub. That says nothing about the service |
| `planned_downtime` | It isn't answering, during downtime it announced |
| `unknown` | Not enough results, or a test that has never passed, so the fault may be ours |

Every problem has a `source`: the service's own reply, its official notice, or our checks, and from where. Two failures in a row can come from two different places.

One failure on its own is marked `unconfirmed` and changes nothing else. A result older than its `stale_after` time should be shown as out of date.

## Rules for anything that shows these results

- It reads the saved files and never contacts an astronomy service when it loads. A live lookup needs a tap, sends one request, and is cached.
- It shows the official status first, where there is one, and says when each check ran.
- It offers more than one alternative where possible, with their limits, and warns against moving big jobs to small services (`keep_it_small`).

## Publishing

Off. `publish.yml` serves `data/status.json` and nothing else through GitHub Pages, after each run and after each push from the laptop. It does nothing until both are done:

1. **Settings → Pages**: set the source to **GitHub Actions**.
2. **Settings → Secrets and variables → Actions → Variables**: add `PUBLISH_RESULTS` with the value `yes`.

## Files

- `services.json`: every address, test query, usage policy, official page and alternative
- `switches.json`: the off switches
- `check.py`: the checker. Python's standard library and curl, nothing to install
- `data/status.json`: what the page reads. Once published, it is the only file served, at `atharvapatil.xyz/astro-status/status.json`
- `data/locations/`: recent results from each place
- `data/history/`: every change of state, by place
- `save.sh`: commits and pushes one place's results
- `taiwan/`: the second checker, for a laptop in Taiwan
- [SERVICES.md](SERVICES.md): notes from testing the services with scripts

## Run it

```sh
python3 -m unittest discover -s tests     # saved replies and a fake server; contacts nobody
python3 check.py --location taiwan          # shows what is due, and sends nothing
python3 check.py --location taiwan --live   # sends it
```

`--data` keeps the results in another folder, and `--proxy socks5h://127.0.0.1:1080` sends the checks through a proxy.

The limits only hold between places that share the same `data/` folder, so each run pulls first and pushes after.

## Two places

GitHub looks at 11 and 41 minutes past the hour, the laptop at 26 and 56. The limits cover both together, so they take turns: whichever asked a service last waits half as long again before asking it again. If the other place goes quiet for 3 hours, for example because the laptop is asleep, the remaining one carries on alone.

To set up the laptop, keep a separate copy of this repository for the checker, because `save.sh` may discard local changes in it:

```sh
git clone git@github.com:ap-13/astro-status.git ~/.local/share/astro-status
cp ~/.local/share/astro-status/taiwan/astro-status.* ~/.config/systemd/user/
systemctl --user daemon-reload
~/.local/share/astro-status/taiwan/run.sh          # shows what is due, and sends nothing
```

To turn it on: `systemctl --user enable --now astro-status.timer`. To turn it off: `systemctl --user disable --now astro-status.timer`. `run.sh` refuses to send anything before 5 January 2027.

To list planned downtime, add `{"id": "gaia-esa", "start": "2026-11-25T11:00:00Z", "end": "2026-12-02T11:00:00Z", "url": "…"}` to `planned_downtime` in `services.json`.

GitHub turns off a schedule after 60 days without activity in the repository.
