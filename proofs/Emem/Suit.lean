import Emem.Ask

/-!
# Is a place good for a crop?

A crop has an absolute range and a best range for soil pH, for the mean temperature of each month of its
growing season, and for the rain of a year. A night at the killing temperature ends it. `verdict` joins the three grades. Rain outside the limits does not give a no:
a field can be irrigated or drained, and the responder does not know if it is.
-/

namespace Emem.Suit

structure Lim where
  lo : Rat
  bestLo : Rat
  bestHi : Rat
  hi : Rat

def Lim.ordered (l : Lim) : Bool := l.lo ≤ l.bestLo && l.bestLo ≤ l.bestHi && l.bestHi ≤ l.hi

inductive Grade | unknown | out | can | best
  deriving DecidableEq, Repr

def grade (l : Lim) : Option Rat → Grade
  | none => .unknown
  | some x => if l.bestLo ≤ x ∧ x ≤ l.bestHi then .best else if l.lo ≤ x ∧ x ≤ l.hi then .can else .out

/-- How good a reading is, from 0 at an absolute limit to 1 in the best range, on a straight line between. -/
def share (l : Lim) (x : Rat) : Rat :=
  if l.bestLo ≤ x ∧ x ≤ l.bestHi then 1
  else if x ≤ l.lo ∨ l.hi ≤ x then 0
  else if x < l.bestLo then (x - l.lo) / (l.bestLo - l.lo)
  else (l.hi - x) / (l.hi - l.bestHi)

private theorem div_unit {a b : Rat} (h0 : 0 ≤ a) (hb : 0 < b) (h : a ≤ b) : 0 ≤ a / b ∧ a / b ≤ 1 := by
  refine ⟨?_, ?_⟩
  · rw [Rat.div_def]; exact Rat.mul_nonneg h0 (Rat.le_of_lt (Rat.inv_pos.mpr hb))
  · have hi : 0 ≤ b⁻¹ := Rat.le_of_lt (Rat.inv_pos.mpr hb)
    have := Rat.mul_le_mul_of_nonneg_right h hi
    rwa [Rat.mul_inv_cancel b (by grind), ← Rat.div_def] at this

theorem share_unit (l : Lim) (x : Rat) : 0 ≤ share l x ∧ share l x ≤ 1 := by
  unfold share
  split; · decide
  split; · decide
  rename_i hb ho
  simp only [not_or] at ho
  split
  · exact div_unit (by grind) (by grind) (by grind)
  · exact div_unit (by grind) (by grind) (by grind)

/-- A stretch of the year as long as the season of the crop: the mean of each month, and the coldest night
that the crop must live through. -/
structure Stretch where
  months : List Rat
  coldest : Rat

def killed (kill : Option Rat) (s : Stretch) : Bool := kill.any (s.coldest ≤ ·)

/-- The worst month decides, so a warm month does not hide a cold one. -/
def stretchGrade (l : Lim) (kill : Option Rat) (s : Stretch) : Grade :=
  if s.months.isEmpty then .unknown
  else if killed kill s then .out
  else if s.months.all fun m => grade l (some m) == .best then .best
  else if s.months.all fun m => grade l (some m) != .out then .can
  else .out

/-- The best grade that any stretch of the year gives. -/
def season (l : Lim) (kill : Option Rat) (ss : List Stretch) : Grade :=
  if ss.isEmpty || ss.any fun s => s.months.isEmpty then .unknown
  else if ss.any fun s => stretchGrade l kill s == .best then .best
  else if ss.any fun s => stretchGrade l kill s == .can then .can
  else .out

inductive Verdict | no | cannotTell | can | well
  deriving DecidableEq, Repr

def verdict (ph temp rain : Grade) : Verdict :=
  if ph = .out ∨ temp = .out then .no
  else if ph = .unknown ∨ temp = .unknown ∨ rain = .unknown ∨ rain = .out then .cannotTell
  else if ph = .best ∧ temp = .best ∧ rain = .best then .well
  else .can

theorem grade_out {l : Lim} {x : Rat} (h : grade l (some x) = .out) : ¬ (l.lo ≤ x ∧ x ≤ l.hi) := by
  intro hh; simp only [grade] at h; split at h <;> simp_all

theorem grade_best {l : Lim} {x : Rat} : grade l (some x) = .best ↔ l.bestLo ≤ x ∧ x ≤ l.bestHi := by
  simp only [grade]; split
  · simp_all
  · split <;> simp_all

theorem grade_in {l : Lim} {x : Rat} (h : grade l (some x) ≠ .out) (o : l.ordered = true) : l.lo ≤ x ∧ x ≤ l.hi := by
  simp only [Lim.ordered, Bool.and_eq_true, decide_eq_true_eq] at o
  simp only [grade] at h
  split at h
  · rename_i hb; exact ⟨by grind, by grind⟩
  · split at h
    · assumption
    · simp at h

/-- The temperature refuses a crop only when every stretch of the year has a killing night or a month outside
the absolute range. -/
theorem season_out {l : Lim} {k : Option Rat} {ss : List Stretch} (h : season l k ss = .out) :
    ∀ s ∈ ss, killed k s = true ∨ ∃ m ∈ s.months, ¬ (l.lo ≤ m ∧ m ≤ l.hi) := by
  intro s hs
  unfold season at h
  split at h; · simp at h
  split at h; · simp at h
  split at h; · simp at h
  rename_i he hb hc
  simp only [Bool.or_eq_true, List.any_eq_true, not_or, not_exists, not_and, beq_iff_eq] at he hb hc
  have e := he.2 s hs; have b := hb s hs; have c := hc s hs
  unfold stretchGrade at b c
  rcases hk : killed k s with _ | _
  · right
    simp only [e, hk, ite_false, Bool.false_eq_true] at b c
    split at b; · simp at b
    rename_i nb
    simp only [nb, ite_false, Bool.false_eq_true] at c
    split at c; · simp at c
    rename_i nc
    refine Classical.byContradiction fun hn => nc (List.all_eq_true.mpr fun m hm => ?_)
    simp only [bne_iff_ne, ne_eq]
    intro ho; exact hn ⟨m, hm, grade_out ho⟩
  · left; rfl

/-- A yes of the temperature names a stretch with no killing night and every month inside the absolute range. -/
theorem season_yes {l : Lim} {k : Option Rat} {ss : List Stretch} (o : l.ordered = true)
    (h : season l k ss = .best ∨ season l k ss = .can) :
    ∃ s ∈ ss, killed k s = false ∧ ∀ m ∈ s.months, l.lo ≤ m ∧ m ≤ l.hi := by
  have good : ∀ s, (stretchGrade l k s = .best ∨ stretchGrade l k s = .can) →
      killed k s = false ∧ ∀ m ∈ s.months, l.lo ≤ m ∧ m ≤ l.hi := by
    intro s hs
    unfold stretchGrade at hs
    split at hs; · simp at hs
    split at hs; · simp at hs
    rename_i hk
    refine ⟨by simpa using hk, fun m hm => grade_in ?_ o⟩
    split at hs
    · rename_i all
      have := List.all_eq_true.mp all m hm
      simp only [beq_iff_eq] at this; simp [this]
    · split at hs
      · rename_i all
        simpa using List.all_eq_true.mp all m hm
      · simp at hs
  unfold season at h
  split at h; · simp at h
  split at h
  · rename_i hb
    obtain ⟨s, hs, g⟩ := List.any_eq_true.mp hb
    exact ⟨s, hs, good s (Or.inl (by simpa using g))⟩
  · split at h
    · rename_i hc
      obtain ⟨s, hs, g⟩ := List.any_eq_true.mp hc
      exact ⟨s, hs, good s (Or.inr (by simpa using g))⟩
    · simp at h

/-- A no always has a broken limit of soil or temperature behind it. Rain alone never gives one. -/
theorem no_iff {ph temp rain : Grade} : verdict ph temp rain = .no ↔ ph = .out ∨ temp = .out := by
  cases ph <;> cases temp <;> cases rain <;> decide

/-- "Well suited" needs all three inside their best range. -/
theorem well_iff {ph temp rain : Grade} :
    verdict ph temp rain = .well ↔ ph = .best ∧ temp = .best ∧ rain = .best := by
  cases ph <;> cases temp <;> cases rain <;> decide

/-- A missing reading never gives "can grow" or "well suited". -/
theorem missing_is_no_yes {ph temp rain : Grade} (h : ph = .unknown ∨ temp = .unknown ∨ rain = .unknown) :
    verdict ph temp rain = .no ∨ verdict ph temp rain = .cannotTell := by
  revert h; cases ph <;> cases temp <;> cases rain <;> decide

open Emem.Ask in
/-- The words that make a question about a crop a question of suitability. -/
structure Wording where
  intents : List Words
  starts : List String
  verbs : List String
  excludes : List String

open Emem.Ask in
/-- "Is this soil good for wheat" has an intent phrase. "Can I grow wheat" has a start word and a verb. -/
def asked (w : Wording) (q : Words) : Bool :=
  !(w.excludes.any q.contains) &&
    (w.intents.any (occurs · q) || (q.head?.any w.starts.contains && w.verbs.any q.contains))

end Emem.Suit
