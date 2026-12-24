//! Swap through a concentrated-liquidity pool (Uniswap V3 and V4, PancakeSwap V3).
//!
//! Ported from `src/v3_pool.rs` of Linus-J/DEX-Arb-Analysis, with these changes:
//! 1. Moving down, the search for the next tick includes the current tick, as Uniswap's does. The old code used
//!    `range(..tick_current)`, so a pool standing exactly on an initialised tick never crossed it.
//! 2. Ticks are known only inside a window. A swap that would leave it fails. The old code went on to
//!    MIN/MAX_TICK as if there were no more ticks.
//! 3. A step also ends at the edge of each bitmap word (256 tick spacings), as in Uniswap. The price is the same without it, but
//!    each step rounds, so exact outputs need the same steps.
//! 4. If liquidity runs out before the input is used up, that is an error, not a partial fill.

use alloy_primitives::{I256, U256};
use std::collections::BTreeMap;
use uniswap_v3_math::{
    swap_math::compute_swap_step,
    tick_math::{get_sqrt_ratio_at_tick, get_tick_at_sqrt_ratio, MAX_TICK, MIN_TICK},
};

/// Why a swap could not be completed.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum End {
    /// The price would leave the window of known ticks while there is still liquidity, or it starts outside it.
    Window,
    /// No liquidity is left up to the edge of the window: the pool has nothing more to give there.
    Empty,
    /// The maths failed (overflow); does not happen with real pools.
    Error,
}

#[derive(Debug, Clone)]
pub struct V3Pool {
    /// Parts per million; for V4 the total swap fee, protocol fee included.
    pub fee: u32,
    pub sqrt_price_x96: U256,
    pub tick: i32,
    pub liquidity: u128,
    pub tick_spacing: i32,
    /// Initialised ticks: tick -> liquidityNet.
    pub ticks: BTreeMap<i32, i128>,
    /// `ticks` is complete for lo..=hi and says nothing about ticks outside.
    pub lo: i32,
    pub hi: i32,
}

impl V3Pool {
    /// Next tick to stop at, and whether it is initialised: `nextInitializedTickWithinOneWord` of Uniswap.
    fn next_tick(&self, tick: i32, down: bool) -> (i32, bool) {
        let c = tick.div_euclid(self.tick_spacing);
        if down {
            let edge = (c >> 8 << 8) * self.tick_spacing;
            match self.ticks.range(edge..=tick).next_back() {
                Some((&t, _)) => (t, true),
                None => (edge, false),
            }
        } else {
            let edge = ((c + 1) | 255) * self.tick_spacing;
            match self.ticks.range(tick + 1..=edge).next() {
                Some((&t, _)) => (t, true),
                None => (edge, false),
            }
        }
    }

    /// Output for an exact input. `zero_for_one`: pay token0, price moves down. The pool keeps the new state.
    /// An error if the known window or the liquidity ends before the whole input is used.
    pub fn swap(&mut self, amount_in: U256, zero_for_one: bool) -> Result<U256, End> {
        if self.tick < self.lo || self.tick > self.hi {
            return Err(End::Window); // ticks between the price and the window are unknown
        }
        let mut left = amount_in;
        let mut out = U256::ZERO;
        while !left.is_zero() {
            let (next, initialised) = self.next_tick(self.tick, zero_for_one);
            let next = next.clamp(MIN_TICK, MAX_TICK);
            if next < self.lo || next > self.hi + 1 {
                return Err(if self.liquidity == 0 { End::Empty } else { End::Window });
            }
            let target = get_sqrt_ratio_at_tick(next).map_err(|_| End::Error)?;
            let (price, step_in, step_out, step_fee) =
                compute_swap_step(self.sqrt_price_x96, target, self.liquidity, I256::try_from(left).map_err(|_| End::Error)?, self.fee)
                    .map_err(|_| End::Error)?;
            left = left.checked_sub(step_in + step_fee).ok_or(End::Error)?;
            out += step_out;
            if price == target {
                if initialised {
                    let net = self.ticks[&next];
                    let net = if zero_for_one { -net } else { net };
                    self.liquidity = self.liquidity.checked_add_signed(net).ok_or(End::Error)?;
                }
                self.tick = if zero_for_one { next - 1 } else { next };
                if !left.is_zero() && (next <= MIN_TICK || next >= MAX_TICK) {
                    return Err(End::Empty);
                }
            } else {
                self.tick = get_tick_at_sqrt_ratio(price).map_err(|_| End::Error)?;
            }
            self.sqrt_price_x96 = price;
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const L: u128 = 1_000_000_000_000_000_000;

    /// Liquidity L in [-600, 600) and another L in [-1200, 0), so tick 0 is an edge.
    fn pool(tick: i32, liquidity: u128) -> V3Pool {
        let ticks = BTreeMap::from([(-1200, L as i128), (-600, L as i128), (0, -(L as i128)), (600, -(L as i128))]);
        V3Pool { fee: 3000, sqrt_price_x96: get_sqrt_ratio_at_tick(0).unwrap(), tick, liquidity, tick_spacing: 60, ticks, lo: -15360, hi: 15359 }
    }

    /// The loop of the old repo, reduced to one pool and with its two tick searches unchanged.
    fn old_simulate_swap(p: &V3Pool, amount_in: U256, zero_for_one: bool) -> Option<U256> {
        let (mut price, mut tick, mut liq, mut left, mut out) = (p.sqrt_price_x96, p.tick, p.liquidity, amount_in, U256::ZERO);
        for _ in 0..200 {
            if left.is_zero() || liq == 0 {
                break;
            }
            let next = if zero_for_one {
                p.ticks.range(..tick).next_back().map(|(&t, _)| t).unwrap_or(MIN_TICK)
            } else {
                p.ticks.range(tick + 1..).next().map(|(&t, _)| t).unwrap_or(MAX_TICK)
            };
            let target = get_sqrt_ratio_at_tick(next).ok()?;
            let (new, i, o, f) = compute_swap_step(price, target, liq, I256::try_from(left).ok()?, p.fee).ok()?;
            left = left.saturating_sub(i + f);
            out += o;
            price = new;
            if new == target {
                if let Some(&net) = p.ticks.get(&next) {
                    liq = liq.checked_add_signed(if zero_for_one { -net } else { net })?;
                }
                tick = if zero_for_one { next - 1 } else { next };
            } else {
                tick = get_tick_at_sqrt_ratio(new).ok()?;
            }
        }
        (!out.is_zero()).then_some(out)
    }

    #[test]
    fn crosses_the_tick_it_stands_on() {
        // At price 1 and tick 0 only [-600, 600) is in range. One step down adds [-1200, 0).
        let amount = U256::from(L / 100);
        let on_tick = pool(0, L).swap(amount, true).unwrap();
        let below = pool(-1, 2 * L).swap(amount, true).unwrap(); // the same pool state after crossing
        assert_eq!(on_tick, below);
        assert!(old_simulate_swap(&pool(0, L), amount, true).unwrap() < on_tick); // old code: half the liquidity
    }

    #[test]
    fn stops_at_the_edge_of_the_known_window() {
        let mut p = pool(0, L);
        p.ticks = BTreeMap::new();
        (p.lo, p.hi) = (-15360, 15359);
        let huge = U256::from(L) * U256::from(1000);
        assert!(p.clone().swap(U256::from(L / 1000), true).is_ok());
        assert!(p.clone().swap(huge, true) == Err(End::Window));
        assert!(p.clone().swap(huge, false) == Err(End::Window));
        assert!(old_simulate_swap(&p, huge, true).is_some()); // old code: constant liquidity for ever
    }

    #[test]
    fn start_outside_the_window_is_an_error() {
        let mut p = pool(0, L);
        (p.lo, p.hi) = (-15360, -1);
        assert_eq!(p.clone().swap(U256::from(1000), true), Err(End::Window)); // towards the window
        (p.lo, p.hi) = (60, 15359);
        assert_eq!(p.clone().swap(U256::from(1000), false), Err(End::Window));
    }

    #[test]
    fn no_partial_fill() {
        assert_eq!(pool(0, L).swap(U256::from(L), true), Err(End::Empty)); // more than both ranges hold
    }

    #[test]
    fn state_is_kept() {
        let mut p = pool(0, L);
        let (a, b) = (U256::from(L / 200), U256::from(L / 100));
        let two = p.swap(a, true).unwrap() + p.swap(a, true).unwrap();
        let one = pool(0, L).swap(b, true).unwrap();
        assert!(one >= two && one - two <= U256::from(3)); // rounding only
        assert_eq!(p.liquidity, 2 * L);
    }

    #[test]
    fn next_tick_stays_in_the_word() {
        let p = pool(0, L);
        assert_eq!(p.next_tick(0, true), (0, true));
        assert_eq!(p.next_tick(-1, true), (-600, true));
        assert_eq!(p.next_tick(-1201, true), (-15360, false));
        assert_eq!(p.next_tick(-1201, false), (-1200, true));
        assert_eq!(p.next_tick(600, false), (15300, false));
        assert_eq!(p.next_tick(-61, false), (-60, false)); // last slot of the word below
    }
}
