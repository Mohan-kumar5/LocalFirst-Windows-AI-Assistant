"""Explicit one-shot own-window action demonstration; no capture/input injection.

The only action is invoking this fixture's own fixed Tk counter button. No
model/tool/network can call this UI, and no outside window is accepted.
Native rendering and focus behavior still require an actual Windows test.
"""
from dataclasses import dataclass
import secrets
import time
import os
import sys
from seyvi_annotation_fixture import ScopeGate, Scope, Rect, TargetSnapshot, normalized_box, Win32
from seyvi_procedure import CounterProcedureJournal

@dataclass(frozen=True)
class Observation:
    scope: Scope
    target: TargetSnapshot
    count: int

@dataclass(frozen=True)
class Plan:
    nonce: str
    observation: Observation
    expected: int
    expires: float

@dataclass(frozen=True)
class Result:
    status: str
    before: int | None = None
    expected: int | None = None
    observed: int | None = None

class OwnCounterGate:
    """Single GUI-thread contract. No general automation or external action API."""
    def __init__(self, hwnd, pid, target_hwnd):
        self.scope_gate = ScopeGate(hwnd, pid)
        if type(target_hwnd) is not int or target_hwnd <= 0 or target_hwnd == hwnd:
            raise ValueError("Invalid own counter identity")
        self.target_hwnd = target_hwnd
        self.pending = None
        self.last_tick = None

    def cancel(self):
        self.pending = None
        self.last_tick = None

    def eligible(self, obs):
        if not isinstance(obs, Observation) or not self.scope_gate.eligible(obs.scope):
            return False
        s, t = obs.scope, obs.target
        if (not isinstance(t, TargetSnapshot) or type(t.hwnd) is not int or
            t.hwnd != self.target_hwnd or type(t.pid) is not int or t.pid != s.pid or
            type(t.root) is not int or t.root != s.hwnd or t.visible is not True or
            not isinstance(t.client, Rect) or type(obs.count) is not int or
            not 0 <= obs.count < 9999):
            return False
        try:
            l, top, r, b = normalized_box(s.client, t.client)
            return r > l and b > top
        except ValueError:
            return False

    def prepare(self, obs, now):
        self.cancel()
        if not self.eligible(obs) or not ScopeGate.valid_time(now):
            return None
        self.pending = Plan(secrets.token_hex(16), obs, obs.count + 1, now + 8)
        self.last_tick = now
        return self.pending

    def current(self, obs, now):
        p = self.pending
        if (p is None or not self.eligible(obs) or not ScopeGate.valid_time(now) or
            now < self.last_tick or now >= p.expires or obs != p.observation):
            self.cancel()
            return False
        self.last_tick = now
        return True

    def approve_and_apply(self, nonce, read, invoke_own_counter, clock=time.monotonic):
        # Called only by the fixture's explicit approval button. The read and
        # callback are fixed in its closure, not supplied by user/model data.
        p = self.pending
        if p is None or type(nonce) is not str or nonce != p.nonce:
            self.cancel()
            return Result("refused")
        try:
            obs, now = read(), clock()
            if not self.current(obs, now):
                return Result("refused")
        except Exception:
            self.cancel()
            return Result("refused")
        # Consume before invoking; never retry an uncertain action or replay.
        self.cancel()
        try:
            invoke_own_counter()
            after = read()
        except Exception:
            return Result("unverified", obs.count, p.expected)
        if (not isinstance(after, Observation) or after.scope != obs.scope or
            after.target != obs.target or type(after.count) is not int or
            after.count != p.expected):
            return Result("unverified", obs.count, p.expected,
                          after.count if isinstance(after, Observation) and type(after.count) is int else None)
        return Result("verified", obs.count, p.expected, after.count)


class ReviewedCountdownGate(OwnCounterGate):
    """One-shot review delay for the fixed own-widget action.

    All calls run on the GUI thread. No input monitoring outside the fixture.
    Consent expires if the GUI stalls or the original observed state changes.
    """
    DELAY = 1.25
    MAX_TICK_GAP = 0.30

    def __init__(self, hwnd, pid, target_hwnd):
        super().__init__(hwnd, pid, target_hwnd)
        self.armed_at = None
        self.procedure = CounterProcedureJournal()

    def cancel(self):
        super().cancel()
        self.armed_at = None

    def arm(self, nonce, read, clock=time.monotonic):
        p = self.pending
        if p is None or type(nonce) is not str or nonce != p.nonce:
            return False
        if self.armed_at is not None:
            self.cancel()
            return False
        try:
            obs, now = read(), clock()
            if not self.current(obs, now) or now + self.DELAY >= p.expires:
                self.cancel()
                return False
        except Exception:
            self.cancel()
            return False
        self.armed_at = now
        return True

    def user_input(self):
        """Own-window pointer/keyboard interaction supersedes armed consent."""
        if self.armed_at is not None:
            self.cancel()
            return True
        return False

    def step(self, nonce, read, invoke_own_counter, clock=time.monotonic):
        p = self.pending
        if p is None or type(nonce) is not str or nonce != p.nonce:
            # An obsolete timer must not consume a newer action.
            return Result("obsolete")
        if self.armed_at is None:
            return Result("refused")
        try:
            obs, now = read(), clock()
            if (not ScopeGate.valid_time(now) or
                    now - self.last_tick > self.MAX_TICK_GAP or
                    not self.current(obs, now)):
                self.cancel()
                return Result("refused")
            if now < self.armed_at + self.DELAY:
                return Result("waiting")
        except Exception:
            self.cancel()
            return Result("refused")
        # The parent repeats identity/state/expiry checks immediately before
        # invoking exactly once and verifies the observed result afterward.
        def fresh_clock():
            t = clock()
            if not ScopeGate.valid_time(t) or t - now > self.MAX_TICK_GAP:
                raise ValueError("Dispatch delayed")
            return t
        result = super().approve_and_apply(nonce, read, invoke_own_counter, fresh_clock)
        if result.status == "verified":
            self.procedure._record_verified(nonce, result.before, result.expected,
                                            result.observed, now)
        return result

    def approve_and_apply(self, nonce, read, invoke_own_counter, clock=time.monotonic):
        # Do not expose an immediate action path on the countdown instance.
        self.cancel()
        return Result("refused")


def run_fixture(tk, api):
    root = tk.Tk()
    root.title("Hover · own-window action fixture")
    root.geometry("680x460")
    root.resizable(False, False)
    status = tk.StringVar(value="Idle. Prepare one action, review it, then approve.")
    count = tk.IntVar(value=0)
    tk.Label(root, text="Own-window verified action", font=("Segoe UI", 18)).pack(pady=12)
    tk.Label(root, text="Only this demo counter can change. No desktop input injection.").pack()
    tk.Label(root, textvariable=count, font=("Segoe UI", 24), width=10).pack()
    def increment():
        if count.get() < 9999:
            count.set(count.get() + 1)
    target = tk.Button(root, text="Manual counter +1", command=increment, width=30)
    target.pack(pady=8)
    controls = tk.Frame(root)
    controls.pack(pady=8)
    tk.Label(root, textvariable=status, wraplength=620, height=3).pack()
    routine_status = tk.StringVar(value="Procedure learning: two independently verified actions.")
    routine_controls = tk.Frame(root)
    routine_controls.pack(pady=4)
    tk.Label(root, textvariable=routine_status, wraplength=620, height=3).pack()
    root.update_idletasks()
    hwnd, child = api.top(root.winfo_id()), target.winfo_id()
    if api.pid(hwnd) != os.getpid() or api.pid(child) != os.getpid():
        root.destroy()
        raise RuntimeError("Own process not verified")
    gate = ReviewedCountdownGate(hwnd, os.getpid(), child)
    state = {"nonce": None, "timer": None}

    def refresh_procedure():
        phase = gate.procedure.state
        labels = {
            "learning": "Procedure learning: two independently verified actions.",
            "review": "Verified twice. Keep this symbolic procedure for this session?",
            "saved": "Procedure kept. Review the hint anytime; each action still requires fresh approval.",
            "declined": "Procedure skipped. No further offer this session.",
        }
        routine_status.set(labels[phase])
        keep.configure(state="normal" if phase == "review" else "disabled")
        skip.configure(state="normal" if phase == "review" else "disabled")
        view.configure(state="normal" if phase == "saved" else "disabled")

    def review_procedure(choice):
        # A separate procedure decision cannot approve the pending action.
        cancel("No pending action · procedure decision only.")
        gate.procedure.review(choice)
        refresh_procedure()

    def view_procedure():
        cancel("No pending action · historical hint only.")
        hint = gate.procedure.hint()
        if hint:
            routine_status.set("Hint: prepare +1; review and approve; verify a fresh counter value. No action started.")

    keep = tk.Button(routine_controls, text="Keep procedure", state="disabled",
                     command=lambda: review_procedure("keep"))
    skip = tk.Button(routine_controls, text="Skip", state="disabled",
                     command=lambda: review_procedure("skip"))
    view = tk.Button(routine_controls, text="View saved hint", state="disabled",
                     command=view_procedure)
    for button in (keep, skip, view):
        button.pack(side="left", padx=5)
    def read():
        return Observation(api.scope(hwnd), api.target_snapshot(target.winfo_id()), count.get())
    def cancel(message="Stopped · no pending action"):
        gate.cancel()
        state["nonce"] = None
        if state["timer"] is not None:
            root.after_cancel(state["timer"])
            state["timer"] = None
        approve.configure(state="disabled")
        status.set(message)
    def tick(nonce):
        if nonce != state["nonce"]:
            return
        state["timer"] = None
        if gate.armed_at is not None:
            r = gate.step(nonce, read, target.invoke)
            if r.status == "verified":
                cancel(f"Verified: counter changed {r.before} → {r.observed}.")
                refresh_procedure()
                return
            if r.status == "unverified":
                cancel("Action outcome unverified: inspect counter, no retry.")
                return
            if r.status != "waiting":
                cancel("Consent canceled or target changed. No action performed.")
                return
        else:
            try:
                if not gate.current(read(), time.monotonic()):
                    cancel("Plan expired or target/count/focus changed. Prepare again.")
                    return
            except Exception:
                cancel("Target unavailable. No action performed.")
                return
        state["timer"] = root.after(50, lambda: tick(nonce))
    def prepare():
        cancel()
        try:
            p = gate.prepare(read(), time.monotonic())
            if p is None:
                cancel("Own target or foreground not verified.")
                return
            state["nonce"] = p.nonce
            status.set(f"Review: increment this counter {p.observation.count} → {p.expected}. Approve within 8 seconds.")
            approve.configure(state="normal")
            state["timer"] = root.after(50, lambda: tick(p.nonce))
        except Exception:
            cancel("Unable to prepare; no action performed.")
    def apply():
        # Arm rather than act. The visible countdown provides time to stop.
        if not gate.arm(state["nonce"], read):
            cancel("Refused: no valid current approval.")
            return
        approve.configure(state="disabled")
        status.set("Approved · acting in 1.25 s. Move pointer, type, Esc or Stop to cancel.")
    tk.Button(controls, text="Prepare +1", command=prepare).pack(side="left", padx=5)
    approve = tk.Button(controls, text="Approve + review delay", state="disabled", command=apply)
    approve.pack(side="left", padx=5)
    tk.Button(controls, text="Stop", command=cancel).pack(side="left", padx=5)
    # Manual interaction with the target immediately invalidates a plan,
    # including keyboard activation. Any count edit invalidates on next read.
    target.bind("<ButtonPress>", lambda _: cancel("Manual input: plan canceled."))
    target.bind("<KeyPress>", lambda _: cancel("Manual input: plan canceled."))
    def takeover(_):
        if gate.user_input():
            cancel("User takeover · pending action canceled.")
    # Local Tk events only; no hooks, key capture or outside input logging.
    root.bind("<Motion>", takeover, add="+")
    root.bind("<Leave>", takeover, add="+")
    root.bind("<ButtonPress>", takeover, add="+")
    root.bind("<KeyPress>", takeover, add="+")
    root.bind("<Escape>", lambda _: cancel(), add="+")
    def close():
        cancel()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()

def main():
    if sys.platform != "win32":
        print("Windows fixture only; no desktop action occurred.", file=sys.stderr)
        return 2
    try:
        import tkinter as tk
    except ImportError:
        return 2
    try:
        api = Win32()
        if not api.set_dpi_awareness():
            return 2
        run_fixture(tk, api)
    except (ImportError, OSError, AttributeError, RuntimeError, ValueError, tk.TclError):
        print("Fixture unavailable; no external action occurred.", file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
