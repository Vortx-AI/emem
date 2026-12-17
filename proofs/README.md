# Proofs (Lean 4)

emem's executable algorithms share one small formula language, `Expr`. This folder states that language in Lean and proves five things:

- **`ieval_sound`:** the range checker never gives a bound that a reading inside the input box can break.
- **`yes_holds` and `no_holds`:** a `yes` or `no` from `verdict` is right for every true value the readings allow. When the error is too wide, the answer is `cannotTell`.
- **`Registry.lean`:** one theorem per formula that stays in the output range it declares. `notProved` lists the formulas that could not be proved. On 16 December 2026 each of those had a false range: an input inside the box gives a value outside it. The responder refuses such a value.
- **Splitting a range:** an interval forgets that two uses of a band are the same number. `staysInCut` halves the range of a band again and again and proves each part. `gen.py` looks for the halvings a formula needs.
- **Exponentials and powers:** `Interp.Good` states what is assumed of them. `e ^ x` is at most `expTop`, and the `q`-th power of `b ^ (p / q)` is at most `b ^ p`.
- **`Ask.lean` and `AskTable.lean`:** how a question gets its formula. The order of the table does not matter, a tie is not guessed, every phrase gets its own formula, and a retired formula is never given.
- **`Measure.lean` and `MeasureTable.lean`:** how a question gets its measurement, and what a reading's error does to a yes or no. Every phrase of the table finds its own measurement, two measurements never share a phrase, and the two lines of each rule are in order. A verdict that holds at both ends of the error range holds for every value between them. The error range of an index, which is a ratio of two reflectances, contains the true value whenever both reflectances are in theirs.
- **`Suit.lean` and `CropTable.lean`:** if a place is good for a crop. A no always has a broken limit of soil or temperature behind it, a missing reading never gives a yes, and the limits of every crop are in order.

**What this does not prove:**
- that a formula describes the world well. That needs outcomes, not proofs.
- rounding. The proofs use exact numbers; the server uses `f64`.
- that the Rust code is the same as these definitions. It is tested against them: `gen.py` writes the exact answers of Lean to `crates/emem-core/testdata/lean_vectors.json`, and `cargo test -p emem-core` compares. A formula with an exponential, a root or a power has no exact answer and is not in that file.
- the input ranges. `ranges.json` says which are the server's and which are our estimates.

Check it (Lean is fetched by [elan](https://github.com/leanprover/elan)):

```sh
cd proofs
lake build
python3 gen.py --check
```

After a change to the registry, run `python3 gen.py`.
