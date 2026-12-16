/-!
# Which formula a question asks for

The responder matches a question with a table of phrases. A phrase is in a question when its words are
there, whole and in order. The longest phrase wins. When the longest phrases belong to two formulas, the
answer is `none`, and the responder does not guess.

`pick` states that rule. The theorems hold for every table; `AskTable.lean` checks the served one.
-/

namespace Emem.Ask

abbrev Words := List String

structure Entry where
  phrase : Words
  key : String
  deriving Repr, DecidableEq

/-- The phrase stands in the question, whole words, in order. -/
def occurs (p : Words) : Words → Bool
  | [] => p.isEmpty
  | w :: ws => p.isPrefixOf (w :: ws) || occurs p ws

def longest (t : List Entry) (q : Words) : Nat :=
  ((t.filter fun e => occurs e.phrase q).map fun e => e.phrase.length).foldr max 0

def winners (t : List Entry) (q : Words) : List String :=
  (t.filter fun e => occurs e.phrase q && e.phrase.length == longest t q).map (·.key)

/-- The formula that the question asks for. -/
def pick (t : List Entry) (q : Words) : Option String :=
  match winners t q with
  | [] => none
  | k :: ks => if ks.all (· == k) then some k else none

theorem le_foldr_max {l : List Nat} {n : Nat} (h : n ∈ l) : n ≤ l.foldr max 0 := by
  induction l with
  | nil => simp at h
  | cons a l ih =>
    simp only [List.foldr_cons]
    rcases List.mem_cons.mp h with rfl | h
    · omega
    · have := ih h; omega

theorem mem_winners {t : List Entry} {q : Words} {k : String} :
    k ∈ winners t q ↔ ∃ e ∈ t, occurs e.phrase q = true ∧ e.phrase.length = longest t q ∧ e.key = k := by
  simp [winners, and_assoc]

theorem pick_eq_some {t : List Entry} {q : Words} {k : String} :
    pick t q = some k ↔ k ∈ winners t q ∧ ∀ k' ∈ winners t q, k' = k := by
  unfold pick
  split
  · rename_i h; simp [h]
  · rename_i a ks h
    simp only [h, List.mem_cons, List.all_eq_true, beq_iff_eq]
    constructor
    · intro hh
      split at hh
      · rename_i all
        simp at hh; subst hh
        exact ⟨Or.inl rfl, fun k' hk => hk.elim id (all k')⟩
      · simp at hh
    · rintro ⟨_, all⟩
      have ha : a = k := all a (Or.inl rfl)
      subst ha
      rw [ite_eq_left]
      intro x hx; exact all x (Or.inr hx)

/-- A picked formula has a phrase that stands in the question, and no phrase in the question is longer. -/
theorem pick_sound {t : List Entry} {q : Words} {k : String} (h : pick t q = some k) :
    ∃ e ∈ t, e.key = k ∧ occurs e.phrase q = true ∧
      ∀ e' ∈ t, occurs e'.phrase q = true → e'.phrase.length ≤ e.phrase.length := by
  obtain ⟨e, he, ho, hl, hk⟩ := mem_winners.mp (pick_eq_some.mp h).1
  refine ⟨e, he, hk, ho, fun e' he' ho' => ?_⟩
  rw [hl]
  exact le_foldr_max (List.mem_map.mpr ⟨e', List.mem_filter.mpr ⟨he', ho'⟩, rfl⟩)

/-- Two formulas with equally long phrases in one question: no formula is picked. -/
theorem no_guess {t : List Entry} {q : Words} {a b : Entry} (ha : a ∈ t) (hb : b ∈ t)
    (oa : occurs a.phrase q = true) (ob : occurs b.phrase q = true)
    (la : a.phrase.length = longest t q) (lb : b.phrase.length = longest t q)
    (ne : a.key ≠ b.key) : pick t q = none := by
  cases h : pick t q with
  | none => rfl
  | some k =>
    have all := (pick_eq_some.mp h).2
    exact absurd ((all _ (mem_winners.mpr ⟨a, ha, oa, la, rfl⟩)).trans
      (all _ (mem_winners.mpr ⟨b, hb, ob, lb, rfl⟩)).symm) ne

theorem foldr_max_perm {l l' : List Nat} (h : l.Perm l') : l.foldr max 0 = l'.foldr max 0 := by
  induction h with
  | nil => rfl
  | cons a _ ih => simp [ih]
  | swap a b l => simp only [List.foldr_cons]; omega
  | trans _ _ a b => exact a.trans b

/-- The order of the table does not change the answer. -/
theorem pick_order_free {t t' : List Entry} (h : t.Perm t') (q : Words) : pick t q = pick t' q := by
  have hl : longest t q = longest t' q := foldr_max_perm ((h.filter _).map _)
  have hw : ∀ k, k ∈ winners t q ↔ k ∈ winners t' q := by
    intro k; simp only [mem_winners, hl]
    exact ⟨fun ⟨e, he, r⟩ => ⟨e, h.mem_iff.mp he, r⟩, fun ⟨e, he, r⟩ => ⟨e, h.mem_iff.mpr he, r⟩⟩
  have step : ∀ k, pick t q = some k ↔ pick t' q = some k := by
    intro k; simp only [pick_eq_some, hw]
  cases h1 : pick t q with
  | some k => exact ((step k).mp h1).symm
  | none =>
    cases h2 : pick t' q with
    | none => rfl
    | some k => rw [(step k).mpr h2] at h1; simp at h1

/-- Every phrase of the table, asked on its own, gets its own formula: no entry is hidden by another. -/
def allReachable (t : List Entry) : Bool := t.all fun e => pick t e.phrase == some e.key

end Emem.Ask
