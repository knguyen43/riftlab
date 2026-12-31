/// Vary deals and action sampling while keeping the same ordered matchup,
/// starting-seat and sideboard schedules. A missing offset replays CI seeds.
pub fn seed_offset() -> u64 {
    match std::env::var("RIFTLAB_QA_SEED_OFFSET") {
        Ok(s) => {
            let offset = s
                .parse::<u32>()
                .expect("RIFTLAB_QA_SEED_OFFSET must be a nonnegative 32-bit integer");
            println!("QA seed offset {offset}");
            u64::from(offset)
        }
        Err(std::env::VarError::NotPresent) => 0,
        Err(e) => panic!("Invalid RIFTLAB_QA_SEED_OFFSET: {e}"),
    }
}
