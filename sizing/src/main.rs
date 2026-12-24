//! One JSON problem per line on stdin, one JSON answer per line on stdout, same order. See scripts/06b_size_arbs.py.

use alloy_primitives::U256;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use sizing::{
    v3_pool::{End, V3Pool},
    Cycle, Pool, V2Pool,
};
use std::io::{BufRead, Write};

#[derive(Deserialize)]
struct InPool {
    kind: String,
    fee: u32,
    #[serde(default)]
    reserve0: U256,
    #[serde(default)]
    reserve1: U256,
    #[serde(default)]
    sqrt_price: U256,
    #[serde(default)]
    tick: i32,
    #[serde(default)]
    liquidity: String,
    #[serde(default)]
    tick_spacing: i32,
    #[serde(default)]
    ticks: Vec<(i32, String)>,
    #[serde(default)]
    lo: i32,
    #[serde(default)]
    hi: i32,
}

#[derive(Deserialize)]
struct Problem {
    id: String,
    pools: Vec<InPool>,
    legs: Vec<(usize, bool)>,
    /// Realised input of each leg.
    amounts: Vec<U256>,
}

#[derive(Serialize, Default)]
struct Answer {
    id: String,
    /// Simulated output of each leg for its realised input, to compare with the realised output.
    leg_out: Vec<Option<String>>,
    /// Why the first leg that cannot take its realised input fails: "window", "empty", "error" or nothing.
    failed: Option<String>,
    /// Simulated output of the whole cycle for the realised first input.
    cycle_out: Option<String>,
    best_in: Option<String>,
    best_out: Option<String>,
    /// Output of each leg at the best input.
    best_leg_out: Vec<String>,
    /// "window", "empty" or nothing, see `Best::limit`.
    limit: Option<String>,
}

fn pool(p: InPool) -> Result<Pool, String> {
    let bad = |e: std::num::ParseIntError| e.to_string();
    Ok(match p.kind.as_str() {
        "v2" => Pool::V2(V2Pool { fee: p.fee, reserve0: p.reserve0, reserve1: p.reserve1 }),
        "v3" => Pool::V3(V3Pool {
            fee: p.fee,
            sqrt_price_x96: p.sqrt_price,
            tick: p.tick,
            liquidity: p.liquidity.parse().map_err(bad)?,
            tick_spacing: p.tick_spacing,
            ticks: p.ticks.into_iter().map(|(t, n)| Ok((t, n.parse().map_err(bad)?))).collect::<Result<_, String>>()?,
            lo: p.lo,
            hi: p.hi,
        }),
        k => return Err(format!("unknown pool kind {k}")),
    })
}

fn solve(line: &str) -> Result<Answer, String> {
    let p: Problem = serde_json::from_str(line).map_err(|e| e.to_string())?;
    let c = Cycle { pools: p.pools.into_iter().map(pool).collect::<Result<_, _>>()?, legs: p.legs };
    let mut state = c.pools.clone();
    let real: Vec<_> = c.legs.iter().zip(&p.amounts).map(|(&(i, d), &x)| state[i].swap(x, d)).collect();
    let name = |e: End| format!("{e:?}").to_lowercase();
    let best = c.best(p.amounts[0]);
    let mut state = c.pools.clone();
    let mut x = best.as_ref().map(|b| b.amount_in);
    let mut best_leg_out = vec![];
    for &(i, d) in &c.legs {
        x = x.and_then(|v| state[i].swap(v, d).ok());
        best_leg_out.extend(x.map(|v| v.to_string()));
    }
    Ok(Answer {
        id: p.id,
        leg_out: real.iter().map(|r| r.ok().map(|v| v.to_string())).collect(),
        failed: real.iter().find_map(|r| r.err()).map(name),
        cycle_out: c.run(p.amounts[0]).ok().map(|v| v.to_string()),
        best_in: best.as_ref().map(|b| b.amount_in.to_string()),
        best_out: best.as_ref().map(|b| b.amount_out.to_string()),
        best_leg_out,
        limit: best.and_then(|b| b.limit).map(name),
    })
}

fn main() {
    let lines: Vec<String> = std::io::stdin().lock().lines().map(|l| l.expect("stdin")).collect();
    let answers: Vec<String> = lines
        .par_iter()
        .enumerate()
        .map(|(n, l)| serde_json::to_string(&solve(l).unwrap_or_else(|e| panic!("line {}: {e}", n + 1))).unwrap())
        .collect();
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    for a in answers {
        writeln!(out, "{a}").expect("stdout");
    }
}
