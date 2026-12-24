//! How much should have gone into an arbitrage cycle? Exact integer simulation of each pool, then a search for the
//! input with the largest profit in the start token.

pub mod v3_pool;

use alloy_primitives::{U256, U512};
use v3_pool::{End, V3Pool};

/// Constant-product pool. The fee is a field because forks differ (the old repo had 0.3% for all).
#[derive(Debug, Clone)]
pub struct V2Pool {
    pub fee: u32,
    pub reserve0: U256,
    pub reserve1: U256,
}

impl V2Pool {
    pub fn swap(&mut self, amount_in: U256, zero_for_one: bool) -> Result<U256, End> {
        let (rin, rout) = if zero_for_one { (self.reserve0, self.reserve1) } else { (self.reserve1, self.reserve0) };
        let m = U512::from(1_000_000 - self.fee);
        let net = U512::from(amount_in) * m;
        let den = U512::from(rin) * U512::from(1_000_000) + net;
        if den.is_zero() {
            return Err(End::Empty);
        }
        let out = U256::from(net * U512::from(rout) / den);
        let (rin, rout) = (rin + amount_in, rout - out);
        (self.reserve0, self.reserve1) = if zero_for_one { (rin, rout) } else { (rout, rin) };
        Ok(out)
    }
}

#[derive(Debug, Clone)]
pub enum Pool {
    V2(V2Pool),
    V3(V3Pool),
}

impl Pool {
    pub fn swap(&mut self, amount_in: U256, zero_for_one: bool) -> Result<U256, End> {
        match self {
            Pool::V2(p) => p.swap(amount_in, zero_for_one),
            Pool::V3(p) => p.swap(amount_in, zero_for_one),
        }
    }
}

/// A closed cycle: legs are (index into pools, zero_for_one). A pool may appear more than once.
#[derive(Debug, Clone)]
pub struct Cycle {
    pub pools: Vec<Pool>,
    pub legs: Vec<(usize, bool)>,
}

/// Best input and what it gives.
#[derive(Debug, Clone, PartialEq)]
pub struct Best {
    pub amount_in: U256,
    pub amount_out: U256,
    /// Why an input 1% larger cannot be simulated, if so. `Empty`: the best input takes all that a pool has left.
    /// `Window`: the search ran into the end of the known state, and a larger input may be better.
    pub limit: Option<End>,
}

impl Cycle {
    /// Output of the whole cycle, or why a pool cannot be simulated that far.
    pub fn run(&self, amount_in: U256) -> Result<U256, End> {
        let mut pools = self.pools.clone();
        self.legs.iter().try_fold(amount_in, |x, &(i, dir)| pools[i].swap(x, dir))
    }

    /// Profit as a float with sign, exact up to float precision of the difference; -inf if not computable.
    fn profit(&self, x: U256) -> f64 {
        match self.run(x) {
            Ok(y) if y >= x => f64::from(y - x),
            Ok(y) => -f64::from(x - y),
            Err(_) => f64::NEG_INFINITY,
        }
    }

    /// Largest profit over all inputs. `hint` is any input of about the right size (the realised one).
    ///
    /// Coarse to fine: a grid with 8 points per doubling from hint/2^24 up to 2^24*hint, then golden-section search
    /// between the neighbours of the best point. With distinct pools the profit is concave in the input apart
    /// from rounding, so this finds the maximum. If a token has coarse units, the output moves in steps and the result can
    /// miss the best step; that matters only for amounts of dust.
    pub fn best(&self, hint: U256) -> Option<Best> {
        let at = |k: i32| -> U256 {
            let f = 2f64.powf(k.rem_euclid(8) as f64 / 8.0);
            let x = hint * U256::from((f * (1u64 << 32) as f64) as u64) >> 32usize;
            let s = k.div_euclid(8);
            if s >= 0 { x << s as usize } else { x >> (-s) as usize }
        };
        let grid: Vec<(i32, f64)> = (-24 * 8..=24 * 8).map(|k| (k, at(k))).filter(|(_, x)| !x.is_zero()).map(|(k, x)| (k, self.profit(x))).collect();
        let &(k, p) = grid.iter().max_by(|a, b| a.1.total_cmp(&b.1))?;
        if p == f64::NEG_INFINITY {
            return None;
        }
        let (mut a, mut b) = (at(k - 1), at(k + 1));
        while b - a > U256::from(3) && b - a > a >> 40 {
            let d = (b - a) * U256::from(382) / U256::from(1000);
            let (c, e) = (a + d, b - d);
            if self.profit(c) >= self.profit(e) { b = e } else { a = c }
        }
        let mut x = [a, (a + b) >> 1, b, at(k), hint].into_iter().max_by(|x, y| self.profit(*x).total_cmp(&self.profit(*y)))?;
        if x.is_zero() {
            x = hint;
        }
        let limit = self.run(x + x / U256::from(100) + U256::ONE).err();
        Some(Best { amount_in: x, amount_out: self.run(x).ok()?, limit })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v2(fee: u32, a: u128, b: u128) -> Pool {
        Pool::V2(V2Pool { fee, reserve0: U256::from(a), reserve1: U256::from(b) })
    }

    #[test]
    fn v2_matches_the_router_formula() {
        let mut p = V2Pool { fee: 3000, reserve0: U256::from(1_000_000), reserve1: U256::from(2_000_000) };
        // 10000 * 997 * 2000000 / (1000000 * 1000 + 10000 * 997) = 19743.16
        assert_eq!(p.swap(U256::from(10_000), true), Ok(U256::from(19_743)));
        assert_eq!((p.reserve0, p.reserve1), (U256::from(1_010_000), U256::from(1_980_257)));
    }

    #[test]
    fn fee_is_per_pool() {
        let out = |fee| v2(fee, 1 << 60, 1 << 60).swap(U256::from(1u64 << 40), true).unwrap();
        assert!(out(2500) > out(3000));
    }

    #[test]
    fn says_why_a_larger_input_is_not_possible() {
        // Token 1 is worth 100 times more in the V2 pool, so only the end of the V3 pool stops the trade.
        let l = 1_000_000_000_000_000_000u128;
        let v3 = |ticks: &[(i32, i128)]| {
            Pool::V3(V3Pool {
                fee: 3000,
                sqrt_price_x96: U256::ONE << 96usize,
                tick: 0,
                liquidity: l,
                tick_spacing: 60,
                ticks: ticks.iter().copied().collect(),
                lo: -15360,
                hi: 15359,
            })
        };
        let limit = |p: Pool| {
            let c = Cycle { pools: vec![p, v2(3000, 100_000_000 * l, 1_000_000 * l)], legs: vec![(0, true), (1, false)] };
            c.best(U256::from(l / 1000)).unwrap().limit
        };
        assert_eq!(limit(v3(&[(-600, l as i128), (600, -(l as i128))])), Some(End::Empty));
        assert_eq!(limit(v3(&[])), Some(End::Window));
    }

    #[test]
    fn best_input_matches_the_closed_form() {
        // Two V2 pools: x* = (sqrt(f^2 a0 b1 a1 b0) - a0 b1) / (f b1 + f^2 a1) with f = 0.997
        let e = 1_000_000_000_000_000_000u128;
        let (a0, a1, b1, b0) = (1000 * e, 520 * e, 500 * e, 1000 * e);
        let c = Cycle { pools: vec![v2(3000, a0, a1), v2(3000, b0, b1)], legs: vec![(0, true), (1, false)] };
        let f = 0.997f64;
        let (x0, x1, y1, y0) = (a0 as f64, a1 as f64, b1 as f64, b0 as f64);
        let want = ((f * f * x0 * y1 * x1 * y0).sqrt() - x0 * y1) / (f * y1 + f * f * x1);
        for hint in [1e15, 1e18, 1e21] {
            let got = c.best(U256::from(hint as u128)).unwrap();
            assert!((f64::from(got.amount_in) / want - 1.0).abs() < 1e-5, "{} {want}", got.amount_in);
            assert_eq!(got.limit, None);
        }
    }

    #[test]
    fn no_profit_gives_a_tiny_input() {
        let c = Cycle { pools: vec![v2(3000, 1 << 80, 1 << 80), v2(3000, 1 << 80, 1 << 80)], legs: vec![(0, true), (1, false)] };
        let b = c.best(U256::from(1u64 << 40)).unwrap();
        assert!(b.amount_out <= b.amount_in);
    }

    #[test]
    fn reused_pool_keeps_its_state() {
        let c = Cycle { pools: vec![v2(0, 1 << 60, 1 << 60)], legs: vec![(0, true), (0, false)] };
        let x = U256::from(1u64 << 50);
        assert!(c.run(x).unwrap() <= x);
        assert!(x - c.run(x).unwrap() <= U256::from(2));
    }
}
