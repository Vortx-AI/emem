import Emem.Ask

/-!
# What a question asks to be measured, and when a reading says yes

A table gives each measurement its phrases, and the phrases that rule it out. The longest phrase in the
question wins, and of equally long ones the phrase named first. A rule turns a reading into yes or no, and
the verdict must hold for every true value that the error of the reading allows.

The theorems hold for every table and every rule; `MeasureTable.lean` checks the served ones.
-/

namespace Emem.Measure
open Emem.Ask

structure Entry where
  phrase : Words
  key : String
  excludes : List Words
  deriving Repr, DecidableEq

/-- Where the phrase first stands in the question. -/
def place (p : Words) : Words → Option Nat
  | [] => if p.isEmpty then some 0 else none
  | w :: ws => if p.isPrefixOf (w :: ws) then some 0 else (place p ws).map (· + 1)

/-- Longer is more. At the same length, earlier is more. -/
def score (q : Words) (e : Entry) : Option Nat :=
  if e.excludes.any (occurs · q) then none
  else (place e.phrase q).map fun n => e.phrase.length * (q.length + 1) + (q.length - n)

def best (t : List Entry) (q : Words) : Nat := (t.filterMap (score q)).foldr max 0

def winners (t : List Entry) (q : Words) : List String :=
  (t.filter fun e => score q e == some (best t q)).map (·.key)

/-- The measurement that the question asks for. -/
def asked (t : List Entry) (q : Words) : Option String :=
  match winners t q with
  | [] => none
  | k :: ks => if ks.all (· == k) then some k else none

theorem place_le {p : Words} : ∀ {q : Words} {n : Nat}, place p q = some n → n ≤ q.length
  | [], n, h => by simp only [place] at h; split at h <;> simp_all
  | w :: ws, n, h => by
    simp only [place] at h
    split at h
    · simp at h; omega
    · simp only [Option.map_eq_some_iff] at h
      obtain ⟨m, hm, rfl⟩ := h
      have := place_le hm
      simp only [List.length_cons]; omega

theorem place_prefix {p : Words} : ∀ {q : Words} {n : Nat}, place p q = some n → p <+: q.drop n
  | [], n, h => by
    simp only [place] at h
    split at h
    · rename_i e; simp at e; subst e; exact List.nil_prefix
    · simp at h
  | w :: ws, n, h => by
    simp only [place] at h
    split at h
    · rename_i e; simp at h; subst h; simpa using List.isPrefixOf_iff_prefix.mp e
    · simp only [Option.map_eq_some_iff] at h
      obtain ⟨m, hm, rfl⟩ := h
      simpa using place_prefix hm

/-- Two phrases with the same score are the same phrase. -/
theorem same_score_same_phrase {q : Words} {a b : Entry} {s : Nat}
    (ha : score q a = some s) (hb : score q b = some s) : a.phrase = b.phrase := by
  simp only [score] at ha hb
  split at ha
  · simp at ha
  split at hb
  · simp at hb
  simp only [Option.map_eq_some_iff] at ha hb
  obtain ⟨n, hn, rfl⟩ := ha
  obtain ⟨m, hm, e⟩ := hb
  have ln := place_le hn
  have lm := place_le hm
  have hd := congrArg (· / (q.length + 1)) e
  simp only [Nat.mul_comm _ (q.length + 1), Nat.mul_add_div (Nat.succ_pos _)] at hd
  rw [Nat.div_eq_of_lt (by omega), Nat.div_eq_of_lt (by omega)] at hd
  simp only [Nat.add_zero] at hd
  rw [hd] at e
  have nm : n = m := by omega
  subst nm
  exact (List.prefix_of_prefix_length_le (place_prefix hn) (place_prefix hm) (by omega)).eq_of_length (by omega)

theorem max_mem : ∀ {l : List Nat}, l ≠ [] → l.foldr max 0 ∈ l
  | [], h => absurd rfl h
  | [a], _ => by simp
  | a :: b :: l, _ => by
    have ih := max_mem (l := b :: l) (by simp)
    rw [List.foldr_cons]
    rcases Nat.le_total a ((b :: l).foldr max 0) with h | h
    · rw [Nat.max_eq_right h]; exact List.mem_cons_of_mem _ ih
    · rw [Nat.max_eq_left h]; exact List.mem_cons_self

theorem mem_winners {t : List Entry} {q : Words} {k : String} :
    k ∈ winners t q ↔ ∃ e ∈ t, score q e = some (best t q) ∧ e.key = k := by
  simp [winners, and_assoc]

theorem asked_eq_some {t : List Entry} {q : Words} {k : String} :
    asked t q = some k ↔ k ∈ winners t q ∧ ∀ k' ∈ winners t q, k' = k := by
  unfold asked
  split
  · rename_i h; simp [h]
  · rename_i a ks h
    simp only [h, List.mem_cons]
    constructor
    · intro hh
      split at hh
      · rename_i all
        simp at hh all; subst hh
        exact ⟨Or.inl rfl, fun k' hk => hk.elim id (all k')⟩
      · simp at hh
    · rintro ⟨_, all⟩
      have ha : a = k := all a (Or.inl rfl)
      subst ha
      rw [ite_eq_left]
      simp only [List.all_eq_true, beq_iff_eq]
      intro x hx; exact all x (Or.inr hx)

/-- No phrase belongs to two measurements. -/
def oneOwner (t : List Entry) : Bool := t.all fun a => t.all fun b => a.phrase != b.phrase || a.key == b.key

/-- A question that has a phrase of the table always gets a measurement: there are no ties. -/
theorem no_tie {t : List Entry} (one : oneOwner t = true) {q : Words} {e : Entry} (he : e ∈ t)
    {s : Nat} (hs : score q e = some s) : ∃ k, asked t q = some k := by
  have ne : t.filterMap (score q) ≠ [] := List.ne_nil_of_mem (List.mem_filterMap.mpr ⟨e, he, hs⟩)
  obtain ⟨w, hw, sw⟩ := List.mem_filterMap.mp (max_mem ne)
  refine ⟨w.key, asked_eq_some.mpr ⟨mem_winners.mpr ⟨w, hw, sw, rfl⟩, ?_⟩⟩
  intro k' hk
  obtain ⟨v, hv, sv, rfl⟩ := mem_winners.mp hk
  have same := same_score_same_phrase sv sw
  have := List.all_eq_true.mp (List.all_eq_true.mp one v hv) w hw
  simpa [same] using this

/-- The measurement has a phrase in the question, nothing in the question rules it out, and no other entry scores higher. -/
theorem asked_sound {t : List Entry} {q : Words} {k : String} (h : asked t q = some k) :
    ∃ e ∈ t, e.key = k ∧ e.excludes.any (occurs · q) = false ∧ (place e.phrase q).isSome ∧
      ∀ e' ∈ t, ∀ s', score q e' = some s' → ∃ s, score q e = some s ∧ s' ≤ s := by
  obtain ⟨e, he, hs, hk⟩ := mem_winners.mp (asked_eq_some.mp h).1
  refine ⟨e, he, hk, ?_, ?_, fun e' he' s' h' => ⟨_, hs, le_foldr_max (List.mem_filterMap.mpr ⟨e', he', h'⟩)⟩⟩
  · simp only [score] at hs; split at hs
    · simp at hs
    · rename_i x; simpa using x
  · simp only [score] at hs; split at hs
    · simp at hs
    · simp only [Option.map_eq_some_iff] at hs; obtain ⟨n, hn, _⟩ := hs; simp [hn]

/-- The order of the table does not change the answer. -/
theorem asked_order_free {t t' : List Entry} (h : t.Perm t') (q : Words) : asked t q = asked t' q := by
  have hb : best t q = best t' q := foldr_max_perm (h.filterMap _)
  have hw : ∀ k, k ∈ winners t q ↔ k ∈ winners t' q := by
    intro k; simp only [mem_winners, hb]
    exact ⟨fun ⟨e, he, r⟩ => ⟨e, h.mem_iff.mp he, r⟩, fun ⟨e, he, r⟩ => ⟨e, h.mem_iff.mpr he, r⟩⟩
  have step : ∀ k, asked t q = some k ↔ asked t' q = some k := by
    intro k; simp only [asked_eq_some, hw]
  cases h1 : asked t q with
  | some k => exact ((step k).mp h1).symm
  | none =>
    cases h2 : asked t' q with
    | none => rfl
    | some k => rw [(step k).mpr h2] at h1; simp at h1

/-- Every phrase, asked on its own, gets its own measurement. -/
def allReachable (t : List Entry) : Bool := t.all fun e => asked t e.phrase == some e.key

/-! ## The verdict -/

inductive Judgement | yes | no | between
  deriving Repr, DecidableEq

structure Rule where
  yesFrom : Rat
  noFrom : Rat
  higherIsYes : Bool
  /-- At or above this the reading does not measure the quantity. -/
  voidFrom : Option Rat

def Rule.void (r : Rule) (v : Rat) : Bool := match r.voidFrom with | some x => decide (x ≤ v) | none => false

def Rule.judge (r : Rule) (v : Rat) : Judgement :=
  if r.void v then .between
  else if r.higherIsYes then if r.yesFrom ≤ v then .yes else if v < r.noFrom then .no else .between
  else if v ≤ r.yesFrom then .yes else if r.noFrom < v then .no else .between

/-- The verdict for a reading whose true value is from `lo` to `hi`. -/
def Rule.judgeRange (r : Rule) (lo hi : Rat) : Judgement := if r.judge hi = r.judge lo then r.judge lo else .between

/-- A yes or a no is right for every true value in the range. -/
theorem judgeRange_holds (r : Rule) {lo hi v : Rat} (h1 : lo ≤ v) (h2 : v ≤ hi)
    (h : r.judgeRange lo hi ≠ .between) : r.judge v = r.judgeRange lo hi := by
  unfold Rule.judgeRange at *
  split at h
  · rename_i e
    rw [ite_eq_left e]
    unfold Rule.judge Rule.void at *
    cases hv : r.voidFrom <;> cases hh : r.higherIsYes <;> simp only [hv, hh] at * <;> grind
  · simp at h

/-! ## The error of a normalised difference -/

/-- The error of a Sentinel-2 surface reflectance `r`, for `r` of 0 or more: 0.005 and 5 % (Doxani et al. 2018). -/
def err (r : Rat) : Rat := 5 / 1000 + 5 / 100 * r

def ratio (a b : Rat) : Rat := (a - b) / (a + b)
def low (r : Rat) : Rat := max (r - err r) 0
def high (r : Rat) : Rat := r + err r
def ratioLow (a b : Rat) : Rat := ratio (low a) (high b)
def ratioHigh (a b : Rat) : Rat := ratio (high a) (low b)

/-- More of the first band, or less of the second, never lowers the index. -/
theorem ratio_mono {a a' b b' : Rat} (ha : 0 ≤ a) (hb' : 0 ≤ b') (h1 : a ≤ a') (h2 : b' ≤ b)
    (p : 0 < a + b) (p' : 0 < a' + b') : ratio a b ≤ ratio a' b' := by
  unfold ratio
  have key : (a - b) * (a' + b') ≤ (a' - b') * (a + b) := by
    have x : a * b' ≤ a' * b' := Rat.mul_le_mul_of_nonneg_right h1 hb'
    have y : b' * a' ≤ b * a' := Rat.mul_le_mul_of_nonneg_right h2 (by grind)
    grind
  have i := Rat.inv_pos.mpr p
  have i' := Rat.inv_pos.mpr p'
  have m := Rat.mul_le_mul_of_nonneg_right key (Rat.le_of_lt (Rat.mul_pos i i'))
  have c := Rat.mul_inv_cancel (a + b) (by grind)
  have c' := Rat.mul_inv_cancel (a' + b') (by grind)
  rw [Rat.div_def, Rat.div_def]
  have l : (a - b) * (a' + b') * ((a + b)⁻¹ * (a' + b')⁻¹) = (a - b) * (a + b)⁻¹ * ((a' + b') * (a' + b')⁻¹) := by grind
  have r : (a' - b') * (a + b) * ((a + b)⁻¹ * (a' + b')⁻¹) = (a' - b') * (a' + b')⁻¹ * ((a + b) * (a + b)⁻¹) := by grind
  rw [l, r, c, c', Rat.mul_one, Rat.mul_one] at m
  exact m

/-- The true index is in the range when each true reflectance is within its error of the reading. -/
theorem ratio_range_holds {a b x y : Rat} (ha : 0 ≤ a) (hb : 0 ≤ b) (hx : 0 ≤ x) (hy : 0 ≤ y) (p : 0 < x + y)
    (xa : a - err a ≤ x) (xa' : x ≤ a + err a) (yb : b - err b ≤ y) (yb' : y ≤ b + err b) :
    ratioLow a b ≤ ratio x y ∧ ratio x y ≤ ratioHigh a b := by
  have la : low a ≤ x := by unfold low; grind
  have lb : low b ≤ y := by unfold low; grind
  have la0 : 0 ≤ low a := by unfold low; grind
  have lb0 : 0 ≤ low b := by unfold low; grind
  have hap : 0 < high a := by unfold high err; grind
  have hbp : 0 < high b := by unfold high err; grind
  exact ⟨ratio_mono la0 hy la yb' (by grind) p, ratio_mono hx lb0 xa' lb p (by grind)⟩

end Emem.Measure
