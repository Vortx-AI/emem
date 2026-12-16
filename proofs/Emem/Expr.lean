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

/-- A rational above `e ^ x` for `0 ≤ x ≤ 64`: `e ^ t ≤ 1 + t + t²/2 + t³/4` for `0 ≤ t ≤ 1`, and
`e ^ x = (e ^ (x / 64)) ^ 64`. -/
def expTop (x : Rat) : Rat :=
  let t := x / 64
  (1 + t + t * t / 2 + t * t * t / 4) ^ 64

/-- How the functions are computed. The proof holds for every choice that meets `Good`. -/
structure Interp where
  fn : Fn → Rat → Option Rat
  pow : Rat → Rat → Option Rat

structure Interp.Good (I : Interp) : Prop where
  sigmoid : ∀ x y, I.fn .sigmoid x = some y → 0 ≤ y ∧ y ≤ 1
  tanh : ∀ x y, I.fn .tanh x = some y → -1 ≤ y ∧ y ≤ 1
  tanhNonneg : ∀ x y, 0 ≤ x → I.fn .tanh x = some y → 0 ≤ y
  expNonneg : ∀ x y, I.fn .exp x = some y → 0 ≤ y
  expLe : ∀ x y h, I.fn .exp x = some y → x ≤ h → 0 ≤ h → h ≤ 64 → y ≤ expTop h
  powNonneg : ∀ b e y, 0 ≤ b → I.pow b e = some y → 0 ≤ y
  powOne : ∀ b e y, 1 ≤ b → 0 ≤ e → I.pow b e = some y → 1 ≤ y
  /-- `b ^ (p / q)` is the number whose `q`-th power is `b ^ p`. -/
  powRoot : ∀ b e y, 0 ≤ b → 0 ≤ e → I.pow b e = some y → y ^ e.den ≤ b ^ e.num.toNat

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

/-- The first `k / 256` whose `q`-th power reaches `h ^ p`, so it is not below `b ^ (p / q)` for `b ≤ h`. -/
def powTop (h e : Rat) : Option Rat :=
  ((List.range 16384).find? fun (k : Nat) => decide (h ^ e.num.toNat ≤ ((k : Rat) / 256) ^ e.den)).map
    fun (k : Nat) => (k : Rat) / 256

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
      if 0 < j.lo then some (i.mul ⟨j.hi⁻¹, j.lo⁻¹⟩)
      else if j.lo = 0 ∧ j.hi = 0 then some ⟨0, 0⟩ -- a division by zero gives no value, so any bound holds
      else none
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
  | .fn .exp e => match ieval box e with
      | some i => if rmax i.hi 0 ≤ 64 then some ⟨0, expTop (rmax i.hi 0)⟩ else none
      | none => none
  | .fn _ _ => none
  | .pow b (.const c) => match ieval box b with
      | some i =>
          if 0 ≤ i.lo ∧ 0 ≤ c then (powTop i.hi c).map fun u => ⟨if 1 ≤ i.lo then 1 else 0, u⟩
          else none
      | none => none
  | .pow _ _ => none

/-! ## Soundness -/

theorem powTop_spec {h e u : Rat} (hu : powTop h e = some u) :
    ∃ k : Nat, (k : Rat) / 256 = u ∧ h ^ e.num.toNat ≤ ((k : Rat) / 256) ^ e.den := by
  unfold powTop at hu
  generalize List.range 16384 = l at hu
  obtain ⟨k, hk, hu⟩ := Option.map_eq_some_iff.mp hu
  subst hu
  have top := List.find?_some hk
  exact ⟨k, rfl, of_decide_eq_true top⟩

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

theorem pow_mono {a b : Rat} (h0 : 0 ≤ a) (h : a ≤ b) (n : Nat) : 0 ≤ a ^ n ∧ a ^ n ≤ b ^ n := by
  induction n with
  | zero => simp [Rat.pow_zero]; decide
  | succ n ih =>
    rw [Rat.pow_succ, Rat.pow_succ]
    refine ⟨Rat.mul_nonneg ih.1 h0, ?_⟩
    have x := Rat.mul_le_mul_of_nonneg_right ih.2 h0
    have y := Rat.mul_le_mul_of_nonneg_left h (c := b ^ n) (by grind)
    grind

theorem pow_lt {a b : Rat} (h0 : 0 ≤ a) (h : a < b) (n : Nat) (hn : 0 < n) : a ^ n < b ^ n := by
  cases n with
  | zero => omega
  | succ n =>
    rw [Rat.pow_succ, Rat.pow_succ]
    have m := pow_mono h0 (Rat.le_of_lt h) n
    have hb : 0 < b := by grind
    have p : 0 < b ^ n := Rat.pow_pos hb
    have x := Rat.mul_le_mul_of_nonneg_right m.2 h0
    have y := Rat.mul_lt_mul_of_pos_left h p
    grind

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
    simp [eval, Option.bind_eq_some_iff] at hv
    simp only [ieval, Option.bind_eq_bind, Option.bind_eq_some_iff] at hi
    obtain ⟨x, hx, y, hy, hy0, rfl⟩ := hv
    obtain ⟨p, hp, q, hq, hi⟩ := hi
    have hb := ihb y q hy hq
    split at hi
    · rename_i h0
      simp at hi; subst hi
      exact mul_has (iha x p hx hp) (inv_has h0 hb.1 hb.2)
    · split at hi
      · simp only [Iv.has] at hb; exact absurd (by grind : y = 0) hy0
      · simp at hi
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
    | exp =>
      simp only [ieval] at hi
      split at hi
      · rename_i j hj
        split at hi
        · rename_i h64
          simp at hi; subst hi
          have hx' := (ih x j hx hj).2
          refine ⟨good.expNonneg x v hv, good.expLe x v _ hv ?_ ?_ h64⟩ <;> simp only [rmax] <;> grind
        · simp at hi
      · simp at hi
    | _ => simp [ieval] at hi
  | pow b e ihb _ =>
    intro v i hv hi
    cases e with
    | const c =>
      simp [eval, Option.bind_eq_some_iff] at hv
      obtain ⟨x, hx, hv⟩ := hv
      simp only [ieval] at hi
      split at hi
      · rename_i j hj
        split at hi
        · rename_i hc
          simp only [Option.map_eq_some_iff] at hi
          obtain ⟨u, hu, rfl⟩ := hi
          obtain ⟨k, rfl, top⟩ := powTop_spec hu
          have hj' := ihb x j hx hj
          have x0 : 0 ≤ x := by have := hj'.1; grind
          have root := good.powRoot x c v x0 hc.2 hv
          have up := (pow_mono x0 hj'.2 c.num.toNat).2
          have k0 : (0 : Rat) ≤ (k : Rat) / 256 := by
            rw [Rat.div_def]; exact Rat.mul_nonneg (Rat.natCast_nonneg) (Rat.le_of_lt (Rat.inv_pos.mpr (by decide)))
          constructor
          · simp only
            split
            · rename_i h1; exact good.powOne x c v (by have := hj'.1; grind) hc.2 hv
            · exact good.powNonneg x c v x0 hv
          · simp only
            rcases Classical.em (v ≤ (k : Rat) / 256) with h | h
            · exact h
            · have := pow_lt k0 (Rat.not_le.mp h) c.den c.den_pos; grind
        · simp at hi
      · simp at hi
    | _ => simp [ieval] at hi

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

/-! ## A range split in halves

An interval loses the link between two uses of one band. On a narrow box it loses little, so each
name in `cuts` halves the range of that band, and both halves must pass. -/

def Box.set (box : Box) (b : String) (i : Iv) : Box := fun c => if c = b then some i else box c

def staysInCut (e : Expr) (lo hi : Rat) : List String → Box → Bool
  | [], box => staysIn box e lo hi
  | b :: cuts, box => match box b with
      | some i =>
          let m := (i.lo + i.hi) / 2
          staysInCut e lo hi cuts (box.set b ⟨i.lo, m⟩) && staysInCut e lo hi cuts (box.set b ⟨m, i.hi⟩)
      | none => staysInCut e lo hi cuts box

theorem staysInCut_sound (I : Interp) (good : I.Good) (env : Env) (e : Expr) (lo hi v : Rat)
    (hv : eval I env e = some v) : ∀ (cuts : List String) (box : Box),
    (∀ b v i, env b = some v → box b = some i → i.has v) →
    staysInCut e lo hi cuts box = true → lo ≤ v ∧ v ≤ hi := by
  intro cuts
  induction cuts with
  | nil => intro box inside h; exact staysIn_sound I good env box inside e lo hi v h hv
  | cons b cuts ih =>
    intro box inside h
    simp only [staysInCut] at h
    split at h
    · rename_i i hi
      simp only [Bool.and_eq_true] at h
      have put : ∀ j : Iv, (∀ x, env b = some x → j.has x) →
          ∀ c x k, env c = some x → (box.set b j) c = some k → k.has x := by
        intro j hj c x k hx hk
        simp only [Box.set] at hk
        split at hk
        · rename_i hc; subst hc; simp at hk; subst hk; exact hj x hx
        · exact inside c x k hx hk
      by_cases low : ∀ x, env b = some x → x ≤ (i.lo + i.hi) / 2
      · exact ih _ (put ⟨i.lo, (i.lo + i.hi) / 2⟩ fun x hx => ⟨(inside b x i hx hi).1, low x hx⟩) h.1
      · refine ih _ (put ⟨(i.lo + i.hi) / 2, i.hi⟩ fun x hx => ⟨?_, (inside b x i hx hi).2⟩) h.2
        simp only [Classical.not_forall] at low
        obtain ⟨y, hy, hlt⟩ := low
        have : x = y := by rw [hx] at hy; exact Option.some.inj hy
        subst this
        exact Rat.le_of_lt (Rat.not_le.mp hlt)
    · exact ih box inside h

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
