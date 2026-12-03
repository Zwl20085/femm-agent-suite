// The mascot's state machine (pure). Pip, the dock's pixel hamster, has one pose at a time:
//   idle     nothing to do (blinks); after NAP_AFTER_MS of idling it naps ("z")
//   queued   the job waits in the queue (taps a foot)
//   working  build / solve / health / field stages (scurries)
//   sweeping a calculation steps through its points (hop-steps)
//   done     the job finished (hops, sparkles)        held CELEBRATE_MS, then idle
//   failed   the job failed (droops)                   held CELEBRATE_MS, then idle
//   cancelled the job was cancelled (dizzy)            held CELEBRATE_MS, then idle
// Its status line is playful but only states what the job record says.

export const NAP_AFTER_MS = 45000;
export const CELEBRATE_MS = 6000;
export const POSES = ["idle", "nap", "queued", "working", "sweeping", "done", "failed", "cancelled"];

const TERMINAL = new Set(["done", "failed", "cancelled"]);

/**
 * The next mascot state. prev: {pose, since, job} (or null); job: the followed job's live record summary
 * {id, state, stage, label, calc: {id, step, total}, position, verdict, failedCalcs} or null; now: ms.
 */
export function nextMascot(prev, job, now) {
  const p = prev || { pose: "idle", since: now, job: null, seenTerminal: null };
  let pose;
  if (job && (job.state === "queued" || job.state === "connecting")) pose = "queued";
  else if (job && job.state === "running") pose = job.calc && job.calc.total ? "sweeping" : "working";
  else if (job && TERMINAL.has(job.state)) {
    // a finished job celebrates once, for CELEBRATE_MS from when the mascot first saw it finished
    if (p.seenTerminal === job.id) pose = now - p.since < CELEBRATE_MS && TERMINAL.has(p.pose) ? p.pose : idleOrNap(p, now);
    else pose = job.state;
  } else pose = idleOrNap(p, now);
  // `since` is when the pose began; idle -> nap keeps it (the nap is the same idle spell)
  const since = pose === p.pose || (pose === "nap" && p.pose === "idle") ? p.since : now;
  const seenTerminal = job && TERMINAL.has(job.state) ? job.id : p.seenTerminal;
  return { pose, since, job: job ? job.id : null, seenTerminal, line: statusLine(pose, job) };
}

function idleOrNap(p, now) {
  const idleSince = p.pose === "idle" || p.pose === "nap" ? p.since : now;
  return now - idleSince >= NAP_AFTER_MS ? "nap" : "idle";
}

function name(id) {
  return String(id || "").replace(/_/g, " ");
}

/** The status line for a pose (true to the job record; never a made-up number). */
export function statusLine(pose, job) {
  switch (pose) {
    case "queued":
      return job && job.position > 1 ? `waiting in line, position ${job.position}` : "waiting for the solver";
    case "working":
      return `busy with ${job && job.label ? job.label : "the model"}`;
    case "sweeping": {
      const c = job.calc;
      return `hopping through ${name(c.id)}: step ${c.step} of ${c.total}`;
    }
    case "done":
      if (job && job.failedCalcs > 0) return `done, but ${job.failedCalcs} calculation${job.failedCalcs > 1 ? "s" : ""} failed (see Messages)`;
      return job && job.verdict ? `all done! model health ${job.verdict}` : "all done!";
    case "failed":
      return "oh no, the run failed (see Messages)";
    case "cancelled":
      return "run cancelled, whee";
    case "nap":
      return "napping; press Run to wake me";
    default:
      return "ready when you are";
  }
}
