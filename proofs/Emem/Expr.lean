/-!
# emem's formula language, and a range checker proved sound

`Expr` mirrors `emem_core::algorithms::Expr`, the language the registry's executable
algorithms are written in. `ieval` bounds a formula over a box of inputs. `ieval_sound`
says the bound always holds: no reading inside the box can give a value outside it.

Arithmetic is exact (`Rat`). The responder computes in `f64`, so a served value can differ
from the exact one by rounding; that gap is not covered here.
-/
namespace Emem

/-- Functions with no exact rational value. Only their stated bounds are used. -/
inductive Fn where
  | sigmoid | tanh | exp | sqrt | log
  deriving Repr, DecidableEq

inductive Expr where
  | band (b : String)
  | const (c : Rat)
  | add (a b : Expr)
  | sub (a b : Expr)
  | mul (a b : Expr)
  | div (a b : Expr)
  | min (a b : Expr)
  | max (a b : Expr)
  | clamp (e : Expr) (lo hi : Rat)
  | ite (c : Expr) (gt : Rat) (t e : Expr)
  | orElse (p f : Expr)
  | fn (f : Fn) (e : Expr)
  | pow (b e : Expr)
  deriving Repr

/-- How the functions are computed. The proof holds for every choice that meets `Good`. -/
structure Interp where
  fn : Fn → Rat → Option Rat
  pow : Rat → Rat → Option Rat

structure Interp.Good (I : Interp) : Prop where
  sigmoid : ∀ x y, I.fn .sigmoid x = some y → 0 ≤ y ∧ y ≤ 1
  tanh : ∀ x y, I.fn .tanh x = some y → -1 ≤ y ∧ y ≤ 1
  tanhNonneg : ∀ x y, 0 ≤ x → I.fn .tanh x = some y → 0 ≤ y

abbrev Env := String → Option Rat

/-- The value of a formula; `none` where the responder returns `None`. -/
def eval (I : Interp) (env : Env) : Expr → Option Rat
  | .band b => env b
  | .const c => some c
  | .add a b => do return (← eval I env a) + (← eval I env b)
  | .sub a b => do return (← eval I env a) - (← eval I env b)
  | .mul a b => do return (← eval I env a) * (← eval I env b)
  | .div a b => do
      let x ← eval I env a
      let y ← eval I env b
      if y = 0 then none else some (x * y⁻¹)
  | .min a b => do
      let x ← eval I env a
      let y ← eval I env b
      return if x ≤ y then x else y
  | .max a b => do
      let x ← eval I env a
      let y ← eval I env b
      return if x ≤ y then y else x
  | .clamp e lo hi => do
      let x ← eval I env e
      let m := if x ≤ lo then lo else x
      return if m ≤ hi then m else hi
  | .ite c gt t e => do
      let x ← eval I env c
      if gt < x then eval I env t else eval I env e
  | .orElse p f => match eval I env p with
      | some v => some v
      | none => eval I env f
  | .fn f e => do I.fn f (← eval I env e)
  | .pow b e => do I.pow (← eval I env b) (← eval I env e)

structure Iv where
  lo : Rat
  hi : Rat
  deriving Repr, DecidableEq

def Iv.has (i : Iv) (x : Rat) : Prop := i.lo ≤ x ∧ x ≤ i.hi

def rmin (a b : Rat) : Rat := if a ≤ b then a else b
def rmax (a b : Rat) : Rat := if a ≤ b then b else a

def Iv.hull (i j : Iv) : Iv := ⟨rmin i.lo j.lo, rmax i.hi j.hi⟩
def Iv.mul (i j : Iv) : Iv :=
  ⟨rmin (rmin (i.lo * j.lo) (i.lo * j.hi)) (rmin (i.hi * j.lo) (i.hi * j.hi)),
   rmax (rmax (i.lo * j.lo) (i.lo * j.hi)) (rmax (i.hi * j.lo) (i.hi * j.hi))⟩

abbrev Box := String → Option Iv

/-- Bounds of a formula over a box; `none` means no bound is known. -/
def ieval (box : Box) : Expr → Option Iv
  | .band b => box b
  | .const c => some ⟨c, c⟩
  | .add a b => do
      let i ← ieval box a
      let j ← ieval box b
      return ⟨i.lo + j.lo, i.hi + j.hi⟩
  | .sub a b => do
      let i ← ieval box a
      let j ← ieval box b
      return ⟨i.lo - j.hi, i.hi - j.lo⟩
  | .mul a b => do
      let i ← ieval box a
      let j ← ieval box b
      return i.mul j
  | .div a b => do
      let i ← ieval box a
      let j ← ieval box b
      if 0 < j.lo then some (i.mul ⟨j.hi⁻¹, j.lo⁻¹⟩) else none
  | .min a b => do
      let i ← ieval box a
      let j ← ieval box b
      return ⟨rmin i.lo j.lo, rmin i.hi j.hi⟩
  | .max a b => do
      let i ← ieval box a
      let j ← ieval box b
      return ⟨rmax i.lo j.lo, rmax i.hi j.hi⟩
  | .clamp e lo hi =>
      if lo ≤ hi then match ieval box e with
        | some i => some ⟨rmin (rmax i.lo lo) hi, rmin (rmax i.hi lo) hi⟩
        | none => some ⟨lo, hi⟩
      else none
  | .ite c gt t e => match ieval box c with
      | some i =>
          if gt < i.lo then ieval box t
          else if i.hi ≤ gt then ieval box e
          else do return (← ieval box t).hull (← ieval box e)
      | none => do return (← ieval box t).hull (← ieval box e)
  | .orElse p f => do return (← ieval box p).hull (← ieval box f)
  | .fn .sigmoid _ => some ⟨0, 1⟩
  | .fn .tanh e => match ieval box e with
      | some i => if 0 ≤ i.lo then some ⟨0, 1⟩ else some ⟨-1, 1⟩
      | none => some ⟨-1, 1⟩
  | .fn _ _ => none
  | .pow _ _ => none

/-! ## Soundness -/

theorem hull_left {i j : Iv} {x : Rat} (h : i.has x) : (i.hull j).has x := by
  simp only [Iv.has, Iv.hull, rmin, rmax] at *; grind

theorem hull_right {i j : Iv} {x : Rat} (h : j.has x) : (i.hull j).has x := by
  simp only [Iv.has, Iv.hull, rmin, rmax] at *; grind

theorem mul_between {lo hi x y : Rat} (h1 : lo ≤ x) (h2 : x ≤ hi) :
    rmin (lo * y) (hi * y) ≤ x * y ∧ x * y ≤ rmax (lo * y) (hi * y) := by
  simp only [rmin, rmax]
  rcases Rat.le_total (a := 0) (b := y) with hy | hy
  · have a := Rat.mul_le_mul_of_nonneg_right h1 hy
    have b := Rat.mul_le_mul_of_nonneg_right h2 hy
    grind
  · have hy' : 0 ≤ -y := by grind
    have a := Rat.mul_le_mul_of_nonneg_right h1 hy'
    have b := Rat.mul_le_mul_of_nonneg_right h2 hy'
    grind

theorem mul_has {i j : Iv} {x y : Rat} (hx : i.has x) (hy : j.has y) :
    (i.mul j).has (x * y) := by
  obtain ⟨x1, x2⟩ := hx
  obtain ⟨y1, y2⟩ := hy
  have a := mul_between (y := y) x1 x2
  have b := mul_between (y := i.lo) y1 y2
  have c := mul_between (y := i.hi) y1 y2
  simp only [Iv.has, Iv.mul]
  simp only [Rat.mul_comm _ i.lo, Rat.mul_comm _ i.hi] at a b c
  simp only [rmin, rmax] at *
  grind

theorem inv_has {lo hi y : Rat} (h0 : 0 < lo) (h1 : lo ≤ y) (h2 : y ≤ hi) :
    hi⁻¹ ≤ y⁻¹ ∧ y⁻¹ ≤ lo⁻¹ := by
  have key : ∀ a b : Rat, 0 < a → a ≤ b → b⁻¹ ≤ a⁻¹ := by
    intro a b ha hab
    have hb : 0 < b := by grind
    have ia : 0 ≤ a⁻¹ := Rat.le_of_lt (Rat.inv_pos.mpr ha)
    have ib : 0 ≤ b⁻¹ := Rat.le_of_lt (Rat.inv_pos.mpr hb)
    have h := Rat.mul_le_mul_of_nonneg_right hab (Rat.mul_nonneg ia ib)
    grind
  exact ⟨key y hi (by grind) h2, key lo y h0 h1⟩

/-- No reading inside the box gives a value outside the bound. -/
theorem ieval_sound (I : Interp) (good : I.Good) (env : Env) (box : Box)
    (inside : ∀ b v i, env b = some v → box b = some i → i.has v) :
    ∀ (e : Expr) (v : Rat) (i : Iv), eval I env e = some v → ieval box e = some i → i.has v := by
  intro e
  induction e with
  | band b => intro v i hv hi; exact inside b v i hv hi
  | const c => intro v i hv hi; simp [eval, ieval] at hv hi; subst hv; subst hi; simp [Iv.has]
  | add a b iha ihb =>
    intro v i hv hi
    simp [eval, ieval, Option.bind_eq_some_iff] at hv hi
    obtain ⟨x, hx, y, hy, rfl⟩ := hv
    obtain ⟨p, hp, q, hq, rfl⟩ := hi
    have := iha x p hx hp; have := ihb y q hy hq
    simp only [Iv.has] at *; grind
  | sub a b iha ihb =>
    intro v i hv hi
    simp [eval, ieval, Option.bind_eq_some_iff] at hv hi
    obtain ⟨x, hx, y, hy, rfl⟩ := hv
    obtain ⟨p, hp, q, hq, rfl⟩ := hi
    have := iha x p hx hp; have := ihb y q hy hq
    simp only [Iv.has] at *; grind
  | mul a b iha ihb =>
    intro v i hv hi
    simp [eval, ieval, Option.bind_eq_some_iff] at hv hi
    obtain ⟨x, hx, y, hy, rfl⟩ := hv
    obtain ⟨p, hp, q, hq, rfl⟩ := hi
    exact mul_has (iha x p hx hp) (ihb y q hy hq)
  | div a b iha ihb =>
    intro v i hv hi
    simp [eval, ieval, Option.bind_eq_some_iff] at hv hi
    obtain ⟨x, hx, y, hy, _, rfl⟩ := hv
    obtain ⟨p, hp, q, hq, h0, rfl⟩ := hi
    have hb := ihb y q hy hq
    exact mul_has (iha x p hx hp) (inv_has h0 hb.1 hb.2)
  | min a b iha ihb =>
    intro v i hv hi
    simp [eval, ieval, Option.bind_eq_some_iff] at hv hi
    obtain ⟨x, hx, y, hy, rfl⟩ := hv
    obtain ⟨p, hp, q, hq, rfl⟩ := hi
    have := iha x p hx hp; have := ihb y q hy hq
    simp only [Iv.has, rmin] at *; grind
  | max a b iha ihb =>
    intro v i hv hi
    simp [eval, ieval, Option.bind_eq_some_iff] at hv hi
    obtain ⟨x, hx, y, hy, rfl⟩ := hv
    obtain ⟨p, hp, q, hq, rfl⟩ := hi
    have := iha x p hx hp; have := ihb y q hy hq
    simp only [Iv.has, rmax] at *; grind
  | clamp e lo hi ih =>
    intro v i hv hi'
    simp [eval, Option.bind_eq_some_iff] at hv
    obtain ⟨x, hx, rfl⟩ := hv
    simp only [ieval] at hi'
    split at hi'
    · split at hi'
      · rename_i j hj
        have := ih x j hx hj
        simp at hi'; subst hi'
        simp only [Iv.has, rmin, rmax] at *; grind
      · simp at hi'; subst hi'
        simp only [Iv.has] at *; grind
    · simp at hi'
  | ite c gt t e ihc iht ihe =>
    intro v i hv hi
    simp [eval, Option.bind_eq_some_iff] at hv
    obtain ⟨x, hx, hv⟩ := hv
    have whole : (do return (← ieval box t).hull (← ieval box e)) = some i → i.has v := by
      intro h
      simp [Option.bind_eq_some_iff] at h
      obtain ⟨p, hp, q, hq, rfl⟩ := h
      split at hv
      · exact hull_left (iht v p hv hp)
      · exact hull_right (ihe v q hv hq)
    simp only [ieval] at hi
    split at hi
    · rename_i j hj
      have hc := ihc x j hx hj
      simp only [Iv.has] at hc
      split at hi
      · have : gt < x := by grind
        simp [this] at hv; exact iht v i hv hi
      · split at hi
        · have : ¬ gt < x := by grind
          simp [this] at hv; exact ihe v i hv hi
        · exact whole hi
    · exact whole hi
  | orElse p f ihp ihf =>
    intro v i hv hi
    simp [ieval, Option.bind_eq_some_iff] at hi
    obtain ⟨a, ha, b, hb, rfl⟩ := hi
    simp only [eval] at hv
    split at hv
    · rename_i w hw
      simp at hv; subst hv
      exact hull_left (ihp w a hw ha)
    · exact hull_right (ihf v b hv hb)
  | fn f e ih =>
    intro v i hv hi
    simp [eval, Option.bind_eq_some_iff] at hv
    obtain ⟨x, hx, hv⟩ := hv
    cases f with
    | sigmoid => simp [ieval] at hi; subst hi; exact good.sigmoid x v hv
    | tanh =>
      have t := good.tanh x v hv
      simp only [ieval] at hi
      split at hi
      · rename_i j hj
        split at hi
        · simp at hi; subst hi
          exact ⟨good.tanhNonneg x v (by have := (ih x j hx hj).1; grind) hv, t.2⟩
        · simp at hi; subst hi; exact t
      · simp at hi; subst hi; exact t
    | _ => simp [ieval] at hi
  | pow b e _ _ => intro v i _ hi; simp [ieval] at hi

/-- `true` only when the formula is proved to stay in `[lo, hi]` over the box. -/
def staysIn (box : Box) (e : Expr) (lo hi : Rat) : Bool :=
  match ieval box e with
  | some i => decide (lo ≤ i.lo) && decide (i.hi ≤ hi)
  | none => false

theorem staysIn_sound (I : Interp) (good : I.Good) (env : Env) (box : Box)
    (inside : ∀ b v i, env b = some v → box b = some i → i.has v)
    (e : Expr) (lo hi v : Rat) (h : staysIn box e lo hi = true) (hv : eval I env e = some v) :
    lo ≤ v ∧ v ≤ hi := by
  simp only [staysIn] at h
  split at h
  · rename_i i hi
    have := ieval_sound I good env box inside e v i hv hi
    simp only [Iv.has] at this
    simp at h; grind
  · simp at h

/-! ## Verdicts that survive measurement error -/

inductive Verdict where
  | yes | no | cannotTell
  deriving Repr, DecidableEq

/-- "Is the formula above `t`?" for readings known only to lie in the box. -/
def verdict (box : Box) (e : Expr) (t : Rat) : Verdict :=
  match ieval box e with
  | some i => if t < i.lo then .yes else if i.hi ≤ t then .no else .cannotTell
  | none => .cannotTell

/-- A `yes` is right for every true value the readings allow. -/
theorem yes_holds (I : Interp) (good : I.Good) (env : Env) (box : Box)
    (inside : ∀ b v i, env b = some v → box b = some i → i.has v)
    (e : Expr) (t v : Rat) (h : verdict box e t = .yes) (hv : eval I env e = some v) : t < v := by
  simp only [verdict] at h
  split at h
  · rename_i i hi
    have := ieval_sound I good env box inside e v i hv hi
    simp only [Iv.has] at this
    grind
  · simp at h

/-- A `no` is right for every true value the readings allow. -/
theorem no_holds (I : Interp) (good : I.Good) (env : Env) (box : Box)
    (inside : ∀ b v i, env b = some v → box b = some i → i.has v)
    (e : Expr) (t v : Rat) (h : verdict box e t = .no) (hv : eval I env e = some v) : v ≤ t := by
  simp only [verdict] at h
  split at h
  · rename_i i hi
    have := ieval_sound I good env box inside e v i hv hi
    simp only [Iv.has] at this
    grind
  · simp at h

end Emem
