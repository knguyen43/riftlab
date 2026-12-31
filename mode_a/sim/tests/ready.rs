use std::process::Command;

#[test]
fn readiness_checks_adapter_constraints_and_missing_effects() {
    let path = std::env::temp_dir().join(format!("riftlab-ready-{}.txt", std::process::id()));
    let run = |mode: &str| {
        Command::new(env!("CARGO_BIN_EXE_pool"))
            .arg(mode)
            .arg(&path)
            .output()
            .unwrap()
    };
    let original = include_str!("../irelia.txt");
    std::fs::write(&path, original).unwrap();
    assert!(run("ready").status.success());
    std::fs::write(&path, original.replace("3 Adaptatron", "2 Adaptatron")).unwrap();
    assert!(run("deck").status.success());
    assert_eq!(run("ready").status.code(), Some(1));
    for (rank, list) in riftlab_sim::pool::registrations() {
        std::fs::write(&path, list).unwrap();
        assert!(run("deck").status.success());
        assert_eq!(
            run("ready").status.success(),
            matches!(
                rank,
                1 | 2
                    | 3
                    | 4
                    | 5
                    | 6
                    | 7
                    | 8
                    | 9
                    | 15
                    | 17
                    | 18
                    | 24
                    | 29
                    | 30
                    | 60
                    | 65
                    | 69
                    | 145
                    | 194
                    | 201
                    | 237
                    | 261
                    | 265
                    | 270
                    | 302
                    | 338
                    | 358
            )
        );
    }
    std::fs::remove_file(&path).unwrap();
    assert_eq!(run("ready").status.code(), Some(2));
}
