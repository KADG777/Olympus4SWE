import { useEffect, useState } from "react";
import type { DagNode } from "../api/types";
import { useT } from "../i18n";
import type { Participant } from "../lib/collaboration";
import { midpoint, type Playback } from "../lib/collaborationPlayback";
import { formatDurationMs } from "../lib/labels";

function clock(us: number) {
  return new Date(Math.floor(us / 1000)).toTimeString().slice(0, 8);
}

export function usePlayback(replay: Playback | undefined, initial: number | null) {
  const [at, setAt] = useState<number | null>(initial);
  const [playing, play] = useState(false);
  const [speed, setSpeed] = useState(30);
  const last = replay?.last;
  const cursor = replay && at !== null ? Math.min(replay.last, Math.max(replay.first, at)) : null;
  const ended = cursor === last;
  useEffect(() => {
    if (!playing) return;
    if (ended || last === undefined) {
      play(false);
      return;
    }
    let then = performance.now();
    const timer = window.setInterval(() => {
      const now = performance.now();
      const elapsed = Math.round((now - then) * 1000 * speed);
      then = now;
      setAt(prev => prev === null ? null : Math.min(last, prev + elapsed));
    }, 100);
    return () => clearInterval(timer);
  }, [playing, speed, ended, last]);

  function seek(us: number | null) {
    play(false);
    setAt(us);
  }
  function toggle() {
    if (!replay) return;
    if (ended || cursor === null) setAt(replay.first);
    play(!playing);
  }
  return { cursor, playing, speed, setSpeed, toggle, seek };
}

export function PlaybackControls({ replay, control, selected, select }: {
  replay: Playback; control: ReturnType<typeof usePlayback>; selected?: string; select: (item?: string) => void;
}) {
  const t = useT();
  const { cursor, playing, speed, setSpeed, toggle, seek } = control;
  const { first, last, attempts } = replay;
  const at = cursor ?? last;
  const active = attempts.filter(row => row.start.us <= at && row.end && row.end.us > at);
  const step = Math.max(1, Math.min(1_000_000, Math.floor((last - first) / 1000)));
  return <div className="coop-player" role="group" aria-label={t("协作回放")}>
    <div className="coop-transport">
      <button type="button" className="btn coop-play" onClick={toggle}
        aria-label={t(playing ? "暂停回放" : "播放回放")}>{playing ? "Ⅱ" : "▶"}</button>
      <strong>{t(cursor === null ? "最新记录" : "只读回放")}</strong>
      <time>{clock(at)}</time>
      <input type="range" min={0} max={last - first} step="any" value={at - first}
        aria-label={t("回放时刻")} aria-valuetext={clock(at)}
        onKeyDown={event => {
          if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
          event.preventDefault();
          seek(Math.min(last, Math.max(first, at + (event.key === "ArrowLeft" ? -step : step))));
        }}
        onChange={e => seek(first + Math.round(e.currentTarget.valueAsNumber))} />
      <select aria-label={t("回放速度")} value={speed} onChange={e => setSpeed(Number(e.currentTarget.value))}>
        {[1, 5, 10, 30, 60, 120].map(n => <option key={n} value={n}>{n}×</option>)}
      </select>
      <button className="btn" type="button" disabled={cursor === null} onClick={() => seek(null)}>{t("回到最新")}</button>
    </div>
    <div className="coop-tags coop-jumps">
      {replay.jumps.map(jump => <button type="button" key={jump.label} className="btn"
        aria-pressed={cursor === jump.at} title={clock(jump.at)}
        onClick={() => { seek(jump.at); select(jump.item); }}>{t(jump.label)}</button>)}
    </div>
    {cursor !== null && <div className="coop-tags coop-now">
      <strong>{active.length ? t("此刻执行 {n} 项", { n: active.length }) : t("此刻无已确认的执行区间")}</strong>
      {active.map(row => <button key={row.start.seq} className="btn" type="button"
        aria-pressed={selected === "task:" + row.task}
        onClick={() => select("task:" + row.task)}>{row.task}</button>)}
    </div>}
  </div>;
}

export function AttemptChart({ replay, cursor, selected, actor, tasks, choose }: {
  replay: Playback; cursor: number | null; selected?: string; actor?: Participant;
  tasks: DagNode[]; choose: (task: string, at: number) => void;
}) {
  const t = useT();
  const { first, last, attempts } = replay;
  const span = last - first;
  const at = cursor ?? last;
  const names = new Map(tasks.map(task => [task.task_id, task.title]));
  const matching = attempts.filter(row => "task:" + row.task === selected);
  const focused = matching.filter(row => row.start.us <= at).at(-1) ?? matching[0];
  const reviews = replay.jumps.filter(jump => jump.item === "delivery");
  const percent = (us: number) => (us - first) / span * 100 + "%";
  return <div className="coop-chart" role="group" aria-label={t("执行时序")}>
    <div className="coop-axis">
      <strong>{t("任务与尝试")}</strong>
      <span>{[0, .25, .5, .75, 1].map(f => <time key={f}>{clock(first + span * f)}</time>)}</span>
      <strong>{t("区间耗时")}</strong>
    </div>
    {attempts.map(row => {
      const { task, start, end, attempt } = row;
      const id = "task:" + task;
      const active = !!end && start.us <= at && at < end.us;
      const duration = end ? end.us - start.us : 0;
      const state = !duration ? "point" : active ? "active" : at < start.us ? "future" : "past";
      const title = names.get(task) + " · #" + start.seq + " " + clock(start.us) + (end ? " → #" + end.seq + " " + clock(end.us) +
        " · " + t(end.label) : " · " + t("仅有起点"));
      return <button type="button" key={start.seq} className="coop-attempt" title={title}
        data-state={state} data-related={actor?.links.has(id)} aria-pressed={focused === row}
        onClick={() => choose(id, midpoint(row))}>
        <span><strong>{task}</strong><small>{t("第 {n} 次尝试", { n: attempt })} · {names.get(task)}</small></span>
        <span className="coop-track">
          <i style={{ left: percent(start.us), width: duration ? duration / span * 100 + "%" : undefined }} />
          {cursor !== null && <b style={{ left: percent(at) }} />}
        </span>
        <span>{duration ? formatDurationMs(duration / 1000) : t("时间点")}{active && <small>{t("运行中")}</small>}</span>
      </button>;
    })}
    {reviews.length > 0 && <div className="coop-review-line">
      <strong>{t("交付复核")}</strong>
      <span className="coop-track">
        {reviews.map(jump => <span key={jump.label} style={{ left: percent(jump.at) }}
          title={clock(jump.at) + " · " + t(jump.label)}>{at >= jump.at ? "◆" : "◇"}</span>)}
        {cursor !== null && <b style={{ left: percent(at) }} />}
      </span>
      <small>{t("时间点")}</small>
    </div>}
    <p className="view-note">{t("全程记录按领取到结束计时。虚线表示后续尝试，单点不计入并行。点击一行回看该次尝试。")}</p>
  </div>;
}
