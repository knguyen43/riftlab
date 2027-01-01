//! Minimal C boundary for the Python adapter. Handles are opaque, uniquely
//! owned boxes. The adapter holds the GIL across each access. Output writes
//! require caller-owned, correctly sized contiguous buffers.
use super::*;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::ptr;

#[no_mangle]
extern "C" fn rl_abi() -> u32 {
    1
}

// Safety contract: only pass live handles produced by rl_new or rl_clone.
// A slot must be exclusively owned during a call that mutates it.
#[no_mangle]
extern "C" fn rl_new(seed: u64, first: usize) -> *mut Game {
    Game::deal(seed, first, &Default::default())
        .map_or(ptr::null_mut(), |g| Box::into_raw(Box::new(g)))
}
#[no_mangle]
unsafe extern "C" fn rl_clone(g: &Game) -> *mut Game {
    Box::into_raw(Box::new(g.clone()))
}
#[no_mangle]
unsafe extern "C" fn rl_free(g: *mut Game) {
    if !g.is_null() {
        drop(unsafe { Box::from_raw(g) })
    }
}
#[no_mangle]
unsafe extern "C" fn rl_info(g: &Game, field: usize) -> i64 {
    match field {
        0 => g.to_move() as i64,
        1 => g.turn() as i64,
        2 | 3 => g.scores[field - 2] as i64,
        4 => {
            if g.error.is_some() {
                -2
            } else {
                g.winner.map_or(-1, |p| p as i64)
            }
        }
        5 => g.decision.as_ref().map_or(-1, |d| d.kind() as i64),
        6 => g.current_turn_player as i64,
        _ => -1,
    }
}
#[no_mangle]
unsafe extern "C" fn rl_legal(g: &Game, out: *mut usize, cap: usize, compact: bool) -> usize {
    if out.is_null() || cap < g.actions.len() {
        return usize::MAX;
    }
    if compact {
        let mut n = 0;
        g.for_each_training_action(|a| {
            unsafe { out.add(n).write(a) };
            n += 1;
        });
        n
    } else {
        unsafe { ptr::copy_nonoverlapping(g.actions.as_ptr(), out, g.actions.len()) }
        g.actions.len()
    }
}
#[no_mangle]
unsafe extern "C" fn rl_encode(g: &Game, v: usize, out: *mut f32, cap: usize) -> bool {
    if out.is_null() || cap != NUM_FEATURES {
        return false;
    }
    catch_unwind(|| {
        g.encode(v, unsafe { std::slice::from_raw_parts_mut(out, cap) })
            .is_ok()
    })
    .unwrap_or(false)
}
#[no_mangle]
unsafe extern "C" fn rl_transition(g: &mut Game, action: usize, seed: u64, sample: bool) -> i32 {
    let result = catch_unwind(AssertUnwindSafe(|| {
        if sample {
            g.determinize(action, seed)
        } else {
            g.step(action)
        }
    }));
    match result {
        Ok(Ok(())) => 0,
        Ok(Err(_)) if g.error.is_none() => 1,
        _ => {
            g.fail("failed native transition");
            2
        }
    }
}

// Distinct from the mirror ABI. Physical slots are randomized by Game::deal.
#[no_mangle]
extern "C" fn rl_pair(seed: u64, first: usize, a: usize, b: usize) -> *mut Game {
    catch_unwind(|| {
        static LISTS: std::sync::OnceLock<std::collections::BTreeMap<usize, Loadout>> =
            std::sync::OnceLock::new();
        let lists = LISTS.get_or_init(|| {
            pool::registrations()
                .into_iter()
                .map(|(r, t)| (r, pool::loadout(&t).expect("registration")))
                .collect()
        });
        let g = Game::deal(
            seed,
            first,
            &[lists.get(&a)?.clone(), lists.get(&b)?.clone()],
        )
        .ok()?;
        Some(Box::into_raw(Box::new(g)))
    })
    .ok()
    .flatten()
    .unwrap_or(ptr::null_mut())
}

// Actor only. First EFFECT_FEATURES floats use the existing encoder.
// Append categorical IDs for visible physical slots and both public legends.
#[no_mangle]
unsafe extern "C" fn rl_actor(g: &Game, out: *mut f32, cap: usize) -> bool {
    if out.is_null() || cap != EFFECT_FEATURES + 82 || g.over() {
        return false;
    }
    catch_unwind(|| {
        let p = g.to_move();
        let row = unsafe { std::slice::from_raw_parts_mut(out, cap) };
        if g.encode(p, &mut row[..EFFECT_FEATURES]).is_err() {
            return false;
        }
        for i in 0..80 {
            row[EFFECT_FEATURES + g.rel(i, p)] = if g.visible(i, p) {
                (g.cards[i].id + 1) as f32
            } else {
                0.
            };
        }
        for j in 0..2 {
            row[EFFECT_FEATURES + 80 + j] = (g.legend_id(j ^ p) + 1) as f32;
        }
        true
    })
    .unwrap_or(false)
}
