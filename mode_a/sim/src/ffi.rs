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
