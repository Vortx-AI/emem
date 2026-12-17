/-!
# One ranked list from several searches

Search asks several sources at once: places, the account's files, its memory, the web. Each gives
its own ranked list. Reciprocal rank fusion (Cormack, Clarke and Buettcher 2009) gives a result
`1 / (k + r)` from each list in which it stands at rank `r` (from 1), and sums them. Results with
the same score are ordered by their token, so the order is the same on every run.

The theorems: the order of the sources does not change a score; a result never loses score by
standing higher in a list or by being found by one more source; and every score is at most the
number of sources over `k + 1`.
-/

namespace Emem.Fuse

theorem inv_anti {a b : Rat} (ha : 0 < a) (h : a ≤ b) : b⁻¹ ≤ a⁻¹ := by
  have hb : 0 < b := by grind
  have e : a⁻¹ - b⁻¹ = (b - a) * (a⁻¹ * b⁻¹) := by grind
  rw [Rat.le_iff_sub_nonneg, e]
  exact Rat.mul_nonneg ((Rat.le_iff_sub_nonneg _ _).mp h)
    (Rat.mul_nonneg (by have := Rat.inv_pos.mpr ha; grind) (by have := Rat.inv_pos.mpr hb; grind))

/-- What a result at 0-based place `i` gets from one list. -/
def atRank (k i : Nat) : Rat := ((k + i + 1 : Nat) : Rat)⁻¹

/-- What a result gets from one list: nothing when the list does not have it. -/
def part (k : Nat) (s : List String) (d : String) : Rat :=
  match s.idxOf? d with
  | some i => atRank k i
  | none => 0

def score (k : Nat) (ss : List (List String)) (d : String) : Rat := (ss.map (part k · d)).sum

theorem atRank_pos (k i : Nat) : 0 < atRank k i := by
  unfold atRank; apply Rat.inv_pos.mpr; have : (0 : Rat) < ((k + i + 1 : Nat) : Rat) := by grind
  exact this

theorem atRank_anti (k : Nat) {i j : Nat} (h : i ≤ j) : atRank k j ≤ atRank k i := by
  unfold atRank
  have hi : (0 : Rat) < ((k + i + 1 : Nat) : Rat) := by grind
  exact inv_anti hi (Rat.natCast_le_natCast.mpr (by omega))

theorem atRank_le_top (k i : Nat) : atRank k i ≤ atRank k 0 := atRank_anti k (Nat.zero_le i)

theorem part_nonneg (k : Nat) (s : List String) (d : String) : 0 ≤ part k s d := by
  unfold part; split
  · have := atRank_pos k ‹Nat›; grind
  · exact Rat.le_refl

theorem part_le_top (k : Nat) (s : List String) (d : String) : part k s d ≤ atRank k 0 := by
  unfold part; split
  · exact atRank_le_top k _
  · have := atRank_pos k 0; grind

/-- The order of the sources does not change a score. -/
theorem score_perm (k : Nat) {ss ss' : List (List String)} (h : ss.Perm ss') (d : String) :
    score k ss d = score k ss' d := by
  unfold score
  induction h with
  | nil => rfl
  | cons s _ ih => simp only [List.map_cons, List.sum_cons]; rw [ih]
  | swap a b l => simp only [List.map_cons, List.sum_cons]; grind
  | trans _ _ ih1 ih2 => rw [ih1, ih2]

theorem sum_le_sum {ss : List (List String)} {f g : List String → Rat} (h : ∀ s ∈ ss, f s ≤ g s) :
    (ss.map f).sum ≤ (ss.map g).sum := by
  induction ss with
  | nil => exact Rat.le_refl
  | cons s ss ih =>
    simp only [List.map_cons, List.sum_cons]
    have a := h s List.mem_cons_self
    have b := ih fun t ht => h t (List.mem_cons_of_mem _ ht)
    grind

/-- A result that every source ranks at least as well as another never scores less. -/
theorem score_mono (k : Nat) (ss : List (List String)) {d e : String}
    (h : ∀ s ∈ ss, part k s e ≤ part k s d) : score k ss e ≤ score k ss d := sum_le_sum h

/-- One more source never lowers a score. -/
theorem score_more (k : Nat) (s : List String) (ss : List (List String)) (d : String) :
    score k ss d ≤ score k (s :: ss) d := by
  unfold score; simp only [List.map_cons, List.sum_cons]
  have := part_nonneg k s d; grind

/-- Every score is at most the number of sources over `k + 1`. -/
theorem score_le (k : Nat) (ss : List (List String)) (d : String) :
    score k ss d ≤ ss.length * atRank k 0 := by
  induction ss with
  | nil => simp [score]
  | cons s ss ih =>
    have := part_le_top k s d
    simp only [score, List.map_cons, List.sum_cons, List.length_cons] at *
    grind

end Emem.Fuse
