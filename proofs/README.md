# Proofs (Lean 4)

emem's executable algorithms share one small formula language, `Expr`. This folder states that language in Lean and proves three things:

- **`ieval_sound`:** the range checker never gives a bound that a reading inside the input box can break.
- **`yes_holds` and `no_holds`:** a `yes` or `no` from `verdict` is right for every true value the readings allow. When the error is too wide, the answer is `cannotTell`.
- **`Registry.lean`:** one theorem per formula that stays in the output range it declares. `notProved` lists the formulas that could not be proved.

**What this does not prove:**
- that a formula describes the world well. That needs outcomes, not proofs.
- rounding. The proofs use exact numbers; the server uses `f64`.
- that the Rust evaluator matches `eval`. The two are written to match and share no code.
- the input ranges. `ranges.json` says which are the server's and which are our estimates.

Check it (Lean is fetched by [elan](https://github.com/leanprover/elan)):

```sh
cd proofs
lake build
python3 gen.py --check
```

After a change to the registry, run `python3 gen.py`.
