/// Formal model of bambuddy's HMS cutter auto-resume policy
/// (deployed in commit 5dcd21651; printer HMS 0300800B `cutter_pause`).
///
/// Policy properties checked here:
///   1. an auto-resume happens only for a pause whose *only* active HMS is the
///      cutter (the BMCU filament-mismatch notices 0500040000010044 /
///      0501040000010044 do not count as other HMS);
///   2. a resume needs the 20 s delay after the pause and the 60 s cooldown
///      after the previous auto-resume;
///   3. at most MAX_ATTEMPTS auto-resumes per job, then escalation to a human;
///   4. runout / AMS / other-HMS / user pauses are never auto-resumed;
///   5. a cutter pause cannot wait forever: it is either resumed or escalated.
///
/// Time is modelled in coarse supervisor "polls" (DELAY_POLLS ~ 20 s,
/// COOLDOWN_POLLS ~ 60 s). Property 5 is a liveness property, and the available
/// backends only check temporal properties together with TLC's implicit
/// stuttering (no fairness in Quint), so it is encoded in two checkable ways:
///   - `cutPauseWaitBounded`: `poll` is only enabled while bambuddy has no
///     ready action, so a cutter pause cannot be stuttered past
///     DELAY_POLLS + COOLDOWN_POLLS polls -- it has to be resumed or escalated;
///   - the `observation`s: both outcomes (auto-resume below the cap, escalation
///     at the cap) must be reachable, so the invariants cannot hold vacuously.
/// A pause state with no enabled successor at all (e.g. a cap that forgets to
/// escalate) is reported as a deadlock by the model checker.
///
/// Deliberate abstractions: the pause cause does not change while a pause is
/// active (each pause is evaluated as a whole), and
/// `BAMBUDDY_HMS_CUTTER_AUTO_RESUME=0` is not modelled -- with the switch off
/// there is simply no auto-resume path and every pause behaves like a
/// non-cutter one.
module cutter_auto_resume {
  // Cutter = cutter HMS alone (plus BMCU mismatch notices); CutterPlusOtherHms
  // = cutter HMS together with some other active HMS, which must not be resumed
  // automatically.
  type PauseCause =
    | Cutter
    | CutterPlusOtherHms
    | Runout
    | AmsError
    | OtherHms
    | UserPause

  type Phase = | Running | Paused | Escalated | Finished

  pure val Causes =
    Set(Cutter, CutterPlusOtherHms, Runout, AmsError, OtherHms, UserPause)

  // Deployed values are 10 attempts / 20 s / 60 s. The attempt cap is kept small
  // so that a bounded check actually reaches the escalation path.
  pure val MAX_ATTEMPTS = 3
  pure val DELAY_POLLS = 1
  pure val COOLDOWN_POLLS = 2

  var phase: Phase
  var cause: PauseCause
  var attempts: int              // auto-resumes performed in the current job
  var pauseAge: int              // polls since the current pause started
  var resumeAge: int             // polls counted since the last auto-resume (see poll)
  var lastResumeWasAuto: bool
  var lastResumeCause: PauseCause
  var nonCutterAutoResumes: int  // monitor: non-cutter pause was auto-resumed
  var earlyAutoResumes: int      // monitor: resumed before delay/cooldown elapsed
  var earlyEscalations: int      // monitor: escalated for a non-cutter / pre-cap pause

  action init = all {
    phase' = Running,
    cause' = Cutter,
    attempts' = 0,
    pauseAge' = 0,
    resumeAge' = 0,
    lastResumeWasAuto' = false,
    lastResumeCause' = Cutter,
    nonCutterAutoResumes' = 0,
    earlyAutoResumes' = 0,
    earlyEscalations' = 0,
  }

  // Environment: the printer reports a pause for c (it may also flap straight
  // back into the same pause after an auto-resume).
  action pause(c: PauseCause): bool = all {
    phase == Running,
    phase' = Paused,
    cause' = c,
    attempts' = attempts,
    pauseAge' = 0,
    resumeAge' = resumeAge,
    lastResumeWasAuto' = lastResumeWasAuto,
    lastResumeCause' = lastResumeCause,
    nonCutterAutoResumes' = nonCutterAutoResumes,
    earlyAutoResumes' = earlyAutoResumes,
    earlyEscalations' = earlyEscalations,
  }

  action pauseAny = {
    nondet c = Causes.oneOf()
    pause(c)
  }

  val autoResumeReady =
    phase == Paused and
    cause == Cutter and
    attempts < MAX_ATTEMPTS and
    pauseAge >= DELAY_POLLS and
    resumeAge >= COOLDOWN_POLLS

  val escalateReady =
    phase == Paused and
    cause == Cutter and
    attempts >= MAX_ATTEMPTS

  action autoResume = all {
    autoResumeReady,
    phase' = Running,
    cause' = cause,
    attempts' = attempts + 1,
    pauseAge' = 0,
    resumeAge' = 0,
    lastResumeWasAuto' = true,
    lastResumeCause' = cause,
    nonCutterAutoResumes' =
      if (cause == Cutter) nonCutterAutoResumes else nonCutterAutoResumes + 1,
    earlyAutoResumes' =
      earlyAutoResumes +
        (if (pauseAge >= DELAY_POLLS and resumeAge >= COOLDOWN_POLLS) 0 else 1),
    earlyEscalations' = earlyEscalations,
  }

  // Cap reached on a cutter pause: hand over to a human, never loop.
  action escalate = all {
    escalateReady,
    phase' = Escalated,
    cause' = cause,
    attempts' = attempts,
    pauseAge' = pauseAge,
    resumeAge' = resumeAge,
    lastResumeWasAuto' = false,
    lastResumeCause' = lastResumeCause,
    nonCutterAutoResumes' = nonCutterAutoResumes,
    earlyAutoResumes' = earlyAutoResumes,
    earlyEscalations' =
      earlyEscalations +
        (if (attempts < MAX_ATTEMPTS or cause != Cutter) 1 else 0),
  }

  // A human resumes any paused (or escalated) job. The attempt budget belongs to
  // the job, so a manual resume does not refund it.
  action manualResume = all {
    phase == Paused or phase == Escalated,
    phase' = Running,
    cause' = cause,
    attempts' = attempts,
    pauseAge' = 0,
    resumeAge' = resumeAge,
    lastResumeWasAuto' = false,
    lastResumeCause' = cause,
    nonCutterAutoResumes' = nonCutterAutoResumes,
    earlyAutoResumes' = earlyAutoResumes,
    earlyEscalations' = earlyEscalations,
  }

  // Time passes (bambuddy's supervisor polls) while nothing can be done yet.
  // Polls are enabled for every pause cause -- real time does not care why the
  // printer is paused -- but never delay a ready resume or escalation.
  // `resumeAge` only advances here, so the cooldown is measured from the last
  // auto-resume up to the next attempt: conservative, never too permissive.
  action poll = all {
    phase == Paused,
    not(autoResumeReady),
    not(escalateReady),
    phase' = phase,
    cause' = cause,
    attempts' = attempts,
    pauseAge' = pauseAge + 1,
    resumeAge' = resumeAge + 1,
    lastResumeWasAuto' = lastResumeWasAuto,
    lastResumeCause' = lastResumeCause,
    nonCutterAutoResumes' = nonCutterAutoResumes,
    earlyAutoResumes' = earlyAutoResumes,
    earlyEscalations' = earlyEscalations,
  }

  // Job boundary: the attempt budget is refilled for the next job.
  action finish = all {
    phase == Running,
    phase' = Finished,
    cause' = cause,
    attempts' = 0,
    pauseAge' = pauseAge,
    resumeAge' = resumeAge,
    lastResumeWasAuto' = lastResumeWasAuto,
    lastResumeCause' = lastResumeCause,
    nonCutterAutoResumes' = nonCutterAutoResumes,
    earlyAutoResumes' = earlyAutoResumes,
    earlyEscalations' = earlyEscalations,
  }

  action newJob = all {
    phase == Finished,
    phase' = Running,
    cause' = cause,
    attempts' = 0,
    pauseAge' = 0,
    resumeAge' = 0,
    lastResumeWasAuto' = false,
    lastResumeCause' = lastResumeCause,
    nonCutterAutoResumes' = nonCutterAutoResumes,
    earlyAutoResumes' = earlyAutoResumes,
    earlyEscalations' = earlyEscalations,
  }

  action step = any {
    pauseAny,
    autoResume,
    escalate,
    manualResume,
    poll,
    finish,
    newJob,
  }

  // 1. Attempts are bounded per job.
  invariant attemptsBounded = attempts <= MAX_ATTEMPTS

  // 2. Runout/AMS/other-HMS/user pauses (and cutter-plus-other-HMS) are never
  //    auto-resumed, no matter how often they flap.
  invariant nonCutterNeverAutoResumed = nonCutterAutoResumes == 0

  // 3. The last resume was automatic only for a pure cutter pause.
  invariant autoResumeOnlyCutter =
    lastResumeWasAuto implies lastResumeCause == Cutter

  // 4. Escalation only for a cutter pause, only once the cap is reached, and it
  //    stays terminal for automatic handling.
  invariant escalateOnlyAtCap = all {
    earlyEscalations == 0,
    (phase == Escalated) implies (cause == Cutter and attempts >= MAX_ATTEMPTS),
    (phase == Escalated) implies not(lastResumeWasAuto),
  }

  // 5. The 20 s delay and the 60 s cooldown are respected on every attempt.
  invariant autoResumeRespectsDelay = earlyAutoResumes == 0

  // 6. Liveness-ish: a cutter pause is always resolved (resumed or escalated)
  //    within DELAY_POLLS + COOLDOWN_POLLS polls.
  invariant cutPauseWaitBounded =
    (phase == Paused and cause == Cutter) implies
      pauseAge <= DELAY_POLLS + COOLDOWN_POLLS

  // 7. The budget is per job.
  invariant attemptsResetPerJob = (phase == Finished) implies attempts == 0

  // Observations (reachability, checked with `quint verify --observation=...`):
  // both good outcomes -- an automatic resume below the cap and the escalation
  // at the cap -- must actually be reachable, otherwise the invariants above
  // could hold vacuously.
  observation autoResumeHappens =
    phase == Running and lastResumeWasAuto and attempts > 0

  observation escalateAtCapHappens =
    phase == Escalated and cause == Cutter and attempts == MAX_ATTEMPTS
}
