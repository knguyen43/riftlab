use riftlab_sim::pool::{audit, loadout, registrations, Pool};
fn main() {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let pool = Pool::global();
    match args.first().map(String::as_str) {
        Some("resources") if args.len() == 2 => {
            use riftlab_sim::pool::resources::{curve, profile};
            let lists = registrations();
            let input = if let Ok(n) = args[1].parse::<usize>() {
                lists.get(&n).cloned().unwrap_or_else(|| {
                    eprintln!("unknown placement");
                    std::process::exit(1)
                })
            } else {
                std::fs::read_to_string(&args[1]).unwrap_or_else(|e| {
                    eprintln!("{e}");
                    std::process::exit(2)
                })
            };
            let p = profile(&input).unwrap_or_else(|report| {
                eprintln!("{report:#?}");
                std::process::exit(1)
            });
            println!(
                "section\tcopies\tcard\tdomains\tenergy\tpower\tassumption\t{}",
                (0..=12)
                    .map(|i| format!("ready_{i}"))
                    .collect::<Vec<_>>()
                    .join("\t")
            );
            for b in p.bills {
                let c = curve(&p.reserve, b.cost);
                println!(
                    "{:?}\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
                    b.section,
                    b.copies,
                    b.card.name,
                    b.card.domains,
                    b.cost.energy,
                    b.card.power.unwrap_or(0),
                    if b.flexible_scenario {
                        "wildcard estimate"
                    } else {
                        "base bill"
                    },
                    (0..=12)
                        .map(|i| format!("{:.6}", c.at(i).unwrap()))
                        .collect::<Vec<_>>()
                        .join("\t")
                );
            }
        }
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
                "pool audit | resources PLACE_OR_PATH | list PLACE | deck PATH | ready PATH | card NAME | candidates LEGEND"
            );
            std::process::exit(2)
        }
    }
}
