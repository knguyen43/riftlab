use riftlab_sim::pool::{audit, loadout, registrations, Pool};
fn main() {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let pool = Pool::global();
    match args.first().map(String::as_str) {
        Some("deck" | "ready") if args.len() == 2 => {
            let s = std::fs::read_to_string(&args[1]).unwrap_or_else(|e| {
                eprintln!("{}: {e}", args[1]);
                std::process::exit(2)
            });
            if args[0] == "ready" {
                match loadout(&s) {
                    Ok(_) => println!("Accepted by the native loadout adapter"),
                    Err(report) => {
                        eprintln!("{report:#?}");
                        std::process::exit(1)
                    }
                }
                return;
            }
            let report = audit(&s);
            println!("{report:#?}");
            if !report.errors.is_empty() {
                std::process::exit(1)
            }
        }
        Some("card" | "candidates") if args.len() > 1 => {
            let Some(c) = pool.get(&args[1..].join(" ")) else {
                eprintln!("unknown card");
                std::process::exit(1)
            };
            if args[0] == "card" {
                println!("{c:#?}")
            } else {
                if c.kind != "legend" {
                    eprintln!("expected a legend");
                    std::process::exit(1)
                }
                for x in pool.candidates(c) {
                    println!(
                        "{}\t{}\t{}\t{}",
                        x.name,
                        x.kind,
                        x.domains,
                        if x.implemented { "native" } else { "missing" }
                    )
                }
            }
        }
        Some("list") if args.len() == 2 => {
            let lists = registrations();
            let Some(s) = args[1].parse::<usize>().ok().and_then(|n| lists.get(&n)) else {
                eprintln!("unknown placement");
                std::process::exit(1)
            };
            print!("{s}");
        }
        None | Some("audit") => {
            println!(
                "{} identities, {} native",
                pool.cards.len(),
                pool.cards.iter().filter(|e| e.implemented).count()
            );
            for (n, s) in registrations() {
                let r = audit(&s);
                println!(
                    "Placement {n}, {} distinct, {} missing, {} issues {}",
                    r.distinct,
                    r.missing.len(),
                    r.errors.len(),
                    r.errors.join(", ")
                );
            }
        }
        _ => {
            eprintln!(
                "pool audit | list PLACE | deck PATH | ready PATH | card NAME | candidates LEGEND"
            );
            std::process::exit(2)
        }
    }
}
