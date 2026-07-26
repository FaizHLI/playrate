# What this is based on

Every claim playrate makes is listed here with the work it rests on, what the tool actually does with it, and where the evidence is weaker than the confident tone on the dashboard might suggest.

A general caveat that applies to all of it: **almost none of this research is about video games.** These are findings about coffee cards, gym attendance, homework completion and infrastructure projects. The mechanisms transfer plausibly to a backlog of games — they're claims about how goals and queues behave, not about any particular domain — but the effect sizes do not transfer, and nothing here should be read as "this will make you finish 65% more games."

---

## 1. Recommending the game closest to done

**The claim on the page:** one recommendation, ranked mostly by how little is left to play.

**The finding.** The goal-gradient effect: effort increases as a goal gets nearer. Kivetz, Urminsky and Zheng resurrected this classic behaviourist result in a human field setting — café customers bought coffee more frequently the closer they got to a free one. Their second finding matters more here: customers given a 12-stamp card with two stamps already filled completed it *faster* than customers given an empty 10-stamp card, despite both needing ten purchases. Perceived progress, not actual remaining effort, drove the acceleration.

**What playrate does.** `metrics/coach.py` scores in-flight games with closeness-to-done weighted highest (0.45), then quickness, recency and your own rating. The in-progress list is sorted nearest-to-done first for the same reason. Progress meters always show accumulated hours rather than starting from empty.

> Kivetz, R., Urminsky, O., & Zheng, Y. (2006). The goal-gradient hypothesis resurrected: purchase acceleration, illusionary goal progress, and customer retention. *Journal of Marketing Research*, 43(1), 39–58.

**Weakness.** The effect is demonstrated over short, well-defined reward schedules. A 40-hour RPG is neither.

---

## 2. The if–then plan

**The claim on the page:** a specific plan pinned to a specific day, rather than "play more".

**The finding.** Implementation intentions — plans in the form "if situation Y occurs, then I will do X" — outperform goal intentions. Gollwitzer and Sheeran's meta-analysis of 94 independent tests (n > 8,000) found a medium-to-large effect on goal attainment, d = 0.65. The mechanism is that specifying the cue makes the opportunity more cognitively accessible and partly automates the response, so starting no longer depends on deciding to start. A much larger meta-analytic update has since aggregated 642 tests.

**What playrate does.** `coach.implementation_intention()` builds one sentence naming the day you demonstrably play most, a block length drawn from your median session, and the recommended game.

> Gollwitzer, P. M., & Sheeran, P. (2006). Implementation intentions and goal achievement: a meta-analysis of effects and processes. *Advances in Experimental Social Psychology*, 38, 69–119.

**Weakness.** This is the strongest evidence in the tool and also the most over-extrapolated. Those 94 tests are overwhelmingly health and academic behaviours — screening attendance, exercise, homework. d = 0.65 is not a figure you should expect for finishing Final Fantasy. Also, the plan is only as good as the day-of-week data behind it, which on a young journal is thin; the dashboard marks it accordingly.

---

## 3. Work in progress and time-to-finish

**The claim on the page:** the number of games you keep on the go sets your time-to-finish more than how much you play.

**The finding.** Little's Law: for a queueing system at steady state, the long-run average number of items in the system equals the long-run average arrival rate multiplied by the average time an item spends in it. Rearranged: **cycle time = work in progress ÷ throughput.** This is a theorem, not an empirical finding — it holds for any arrival process and any service discipline, given stationarity.

**What playrate does.** `metrics/wip.py` counts games on your Playing shelf (plus anything played recently), estimates throughput as finishes per year over a trailing 3-year window, and divides. The counterfactual curve shows time-per-game at every WIP level from 1 to 8.

> Little, J. D. C. (1961). A proof for the queuing formula L = λW. *Operations Research*, 9(3), 383–387.

**Weakness — and it is a real one.** Little's Law requires a system at steady state. A backlog that grows every Steam sale is not stationary, so the absolute months figure is soft. What survives is the *comparison*: the ratio between two WIP levels is robust even when the level itself isn't. The dashboard says this in the panel rather than in a footnote. Throughput is also inferred rather than observed (see §7).

The related claim that task-switching costs 20–40% of productive capacity is widely repeated and traces to Rubinstein, Meyer and Evans (2001) on executive control in task switching. That work measured switching costs on short cognitive tasks in a lab, in the range of *seconds*. Extrapolating it to "40% of your gaming time" is not supported, so playrate does not make that claim.

---

## 4. Using someone else's completion time instead of your own sense of it

**The claim on the page:** hours remaining come from the median completion time other players report, not from an estimate.

**The finding.** The planning fallacy: people underestimate how long their own tasks will take, even when they know similar tasks have overrun, because they reason from an "inside view" — the specifics of this case — rather than the distribution of outcomes for comparable cases. The documented correction is reference-class forecasting: identify a class of similar past cases, establish the distribution, and place the current case in it. Flyvbjerg operationalised this for infrastructure planning, where it is now mandated by some governments.

**What playrate does.** HowLongToBeat's median main-story time is the reference class. `forecast.calibration()` then computes a *second*, personal reference class: the ratio of your actual hours to the median across games you've finished. On the library this was built against that ratio was 1.55 — you take about half again as long as the median player. Hours-remaining is reported against the community median, with the calibrated figure as the pessimistic end of the range.

> Kahneman, D., & Tversky, A. (1979). Intuitive prediction: biases and corrective procedures.
> Lovallo, D., & Kahneman, D. (2003). Delusions of success: how optimism undermines executives' decisions. *Harvard Business Review*, 81(7), 56–63.
> Flyvbjerg, B. (2006). From Nobel Prize to project management: getting risks right. *Project Management Journal*, 37(3), 5–15.

**Weakness.** HowLongToBeat times are self-reported by players motivated enough to submit them, which is not a random sample. A wrong fuzzy title match silently corrupts the estimate, so the matcher is deliberately strict and leaves games unpriced rather than guessing. The personal calibration is computed over games *classified* as finished by the progress rule, which biases it upward — games you sank lots of time into are more likely to clear the threshold. It is clamped to [0.5, 2.5] to stop one outlier dominating.

---

## 5. Temporal landmarks

**The claim on the page:** a suggestion to restart on a Monday or the 1st of the month.

**The finding.** The fresh start effect. Dai, Milkman and Riis found that gym visits, dietary search behaviour and commitments to goals all rise following temporal landmarks — the start of a week, month, year, a birthday, a holiday. The proposed mechanism is that landmarks open a new mental accounting period, relegating a previous imperfect self to the past and prompting a big-picture view.

**What playrate does.** `coach.next_landmark()` finds the nearest of next Monday or the 1st of next month and mentions it if it's within ten days.

> Dai, H., Milkman, K. L., & Riis, J. (2014). The fresh start effect: temporal landmarks motivate aspirational behavior. *Management Science*, 60(10), 2563–2582.

**Weakness.** The field evidence is about *initiating* aspirational behaviour, not sustaining it — and later work finds fresh starts can also *reduce* persistence in some settings. This is the lightest-touch feature in the tool: one clause in one sentence.

---

## 6. Why only one recommendation

**The claim on the page:** explicitly labelled as a design stance, not a finding.

This is the one place where the obvious citation does not hold up, and the dashboard says so. Iyengar and Lepper's jam study — 24 varieties attracted more browsers but produced roughly a tenth the purchase rate of 6 — is the standard reference for choice overload. It did not survive aggregation: Scheibehenne, Greifeneder and Todd meta-analysed 63 conditions from 50 published and unpublished experiments (n = 5,036) and found a **mean effect size of virtually zero**, with large between-study variance and no reliably identified moderators.

So playrate does not claim that showing you fewer games makes you likelier to play one. It shows one game because a dashboard that recommends four games recommends nothing.

> Iyengar, S. S., & Lepper, M. R. (2000). When choice is demotivating. *Journal of Personality and Social Psychology*, 79(6), 995–1006.
> Scheibehenne, B., Greifeneder, R., & Todd, P. M. (2010). Can there ever be too many options? A meta-analytic review of choice overload. *Journal of Consumer Research*, 37(3), 409–425.

---

## 7. How "finished" is decided

Not from research — from the data available, and it is the biggest source of error in the tool.

Backloggd's library filter distinguishes only playing / played / backlog / wishlist. Its per-log statuses (Completed, Retired, Shelved, Abandoned) are not addressable from a URL, and the account this was built against had **zero** recorded finish events, which is normal: almost nobody marks completion reliably.

So finishing is inferred, in `metrics/outcome.py`:

| Outcome | Rule |
|---|---|
| finished | hours ≥ 80% of the reference completion time, or ≥ 60% of achievements when no time exists |
| in progress | on your Playing shelf and played within 45 days — your own shelf overrides the inference |
| dropped | started, not finished, untouched for 45+ days |
| endless | no meaningful completion time (see below) |
| unplayed | never launched |

**Endless detection** matters more than it sounds. Treat Rocket League as finishable and it reports as "abandoned at 4%", dragging down a completion rate it was never part of. The sharpest available signal is HowLongToBeat's completionist-to-main ratio: measured against a real library, Rocket League is 23×, Destiny 2 and Bloons TD 6 are 16×, Risk of Rain 2 is 13×, Overwatch 6.4×, Street Fighter 6 4.2× — against Forza Horizon 6 at 2.7×, Portal 2 at 2.6× and Outer Wilds at 1.7×, all of which genuinely end. The threshold is 4.0. Games with no completionist figure fall back to "played ≥ 4× the whole main story".

Dates come from Steam's `rtime_last_played`, which exists for every app you have ever launched — a decade of history on the library this was built against. That dates when a game *stopped*, which is what a finish rate needs. It does not date when a game *started*, so time-to-finish for past games is not reported.

**Every threshold in that table is a judgement call**, they all live at the top of `metrics/outcome.py`, and they are yours to change.

---

## 8. Confidence

Reporting "you finish 41% of the games you start" identically whether it rests on 116 games or 3 is lying by omission. Every metric returns a `Stat` carrying its observation count, and `metrics/confidence.py` maps that to high (≥30), medium (≥10), low (≥3) or none. The dashboard renders the level next to the value and marks anything thin.

There is no attempt at confidence intervals. Most of these quantities aren't sampled from anything stationary, so an interval would imply a rigour that isn't there.

---

## Things deliberately not built

- **Hour-of-day heatmaps.** Neither Backloggd's journal nor Steam records what time you played, only the date. A time-of-day view would be invented.
- **Streaks.** Easy to compute, and they punish exactly the rest days that keep a hobby a hobby. The goal here is finishing games, not playing every day.
- **Predicted enjoyment or recommendations of new games.** The backlog is already too big; the tool has no business making it bigger.
