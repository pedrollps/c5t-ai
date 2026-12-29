//! The c5t-ui command: open a screen, print it as text or JSON, check the config, or notify Herdr.

use c5t_ui::app::{App, Screen, screen_named};
use c5t_ui::{config, data, herdr, notify, print, tui};
use clap::{Parser, Subcommand};
use std::process::ExitCode;

#[derive(Parser)]
#[command(name = "c5t-ui", version, about = "c5t screens for Herdr panes")]
struct Cli {
    /// ui.toml (default: $C5T_UI_CONFIG or ./ui.toml)
    #[arg(long, global = true)]
    config: Option<String>,
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Open a screen: annex, evidence, book, gallery, ops, decision or diff
    #[command(name = "open", alias = "screen")]
    Open {
        screen: String,
        #[arg(long)]
        print: bool,
        #[arg(long)]
        json: bool,
    },
    /// Tell Herdr about FAILs not announced before
    Notify,
    /// Load ui.toml and the data, list any problem
    CheckConfig,
    /// Open the c5t layout in Herdr (Anexo A, evidence, ops, decision)
    Layout {
        /// print the herdr commands instead of running them
        #[arg(long)]
        dry_run: bool,
    },
    #[command(external_subcommand)]
    Screen(Vec<String>),
}

fn view(cfg: config::Config, name: &str, print_text: bool, json: bool) -> Result<ExitCode, String> {
    let screen = screen_named(name).ok_or_else(|| format!("unknown screen {name:?}"))?;
    if !(print_text || json) {
        tui::run(App::new(cfg, screen)).map_err(|e| e.to_string())?;
        return Ok(ExitCode::SUCCESS);
    }
    let d = data::load(&cfg);
    match (json, screen) {
        (true, Screen::Annex) => println!("{}", print::annex_json(&d)),
        (true, Screen::Ops) => println!("{}", print::ops_json(&d)),
        (true, _) => return Err(format!("--json works for annex and ops, not {name}")),
        _ => println!("{}", print::lines(screen, &d).join("\n")),
    }
    for e in &d.errors {
        eprintln!("error: {e}");
    }
    Ok(if d.errors.is_empty() {
        ExitCode::SUCCESS
    } else {
        ExitCode::from(1)
    })
}

/// `c5t-ui annex --print` works like the Python ui: the screen name is the subcommand.
fn screen_args(args: &[String]) -> Result<(String, bool, bool), String> {
    let (name, rest) = args.split_first().ok_or("no screen named")?;
    let mut flags = (false, false);
    for a in rest {
        match a.as_str() {
            "--print" => flags.0 = true,
            "--json" => flags.1 = true,
            other => return Err(format!("unknown option {other:?}")),
        }
    }
    Ok((name.clone(), flags.0, flags.1))
}

fn layout(dry: bool) -> Result<ExitCode, String> {
    let (binary, plugin) = (herdr::binary(""), herdr::plugin_id());
    if dry {
        println!("{}", herdr::dry_run(&binary, &plugin).join("\n"));
    } else {
        let panes = herdr::open_layout(&binary, &plugin)?;
        println!("opened {} panes: {}", panes.len(), panes.join(", "));
    }
    Ok(ExitCode::SUCCESS)
}

fn run(cli: Cli) -> Result<ExitCode, String> {
    if let Command::Layout { dry_run } = cli.command {
        return layout(dry_run);
    }
    let cfg = config::load(&config::find(cli.config.as_deref())?)?;
    match cli.command {
        Command::Open {
            screen,
            print,
            json,
        } => view(cfg, &screen, print, json),
        Command::Screen(args) => {
            let (name, p, j) = screen_args(&args)?;
            view(cfg, &name, p, j)
        }
        Command::Notify => {
            let d = data::load(&cfg);
            let state = notify::state_path(cfg.state.as_deref())?;
            let new = notify::check(&d.receipts, &state, &notify::herdr_bin(&cfg.herdr_bin))?;
            println!(
                "{} new FAIL(s){}",
                new.len(),
                if new.is_empty() {
                    String::new()
                } else {
                    format!(": {}", new.join(", "))
                }
            );
            Ok(ExitCode::SUCCESS)
        }
        Command::Layout { .. } => unreachable!("handled before the config is read"),
        Command::CheckConfig => {
            let d = data::load(&cfg);
            println!(
                "{} receipts, {} Anexo A rows, {} book items, {} gallery files",
                d.receipts.len(),
                d.rows.len(),
                d.items.len(),
                d.entries.len()
            );
            d.errors.iter().for_each(|e| println!("error: {e}"));
            Ok(if d.errors.is_empty() {
                ExitCode::SUCCESS
            } else {
                ExitCode::from(1)
            })
        }
    }
}

/// In a Herdr pane, a pane whose program exits at once just vanishes; keep the error on screen.
fn hold_in_herdr_pane() {
    if std::env::var_os("HERDR_PLUGIN_ENTRYPOINT_ID").is_some() {
        eprintln!("Press Enter to close this pane.");
        let mut line = String::new();
        let _ = std::io::stdin().read_line(&mut line);
    }
}

fn main() -> ExitCode {
    run(Cli::parse()).unwrap_or_else(|e| {
        eprintln!("c5t-ui: {e}");
        hold_in_herdr_pane();
        ExitCode::from(2)
    })
}
