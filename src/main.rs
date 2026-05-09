use std::path::PathBuf;

use anyhow::Result;
use clap::{Parser, Subcommand};

use keylog::capture::daemon;
use keylog::display::report::format_report;
use keylog::storage::database::Database;

#[derive(Parser)]
#[command(name = "keylog", about = "Adaptive typing habit analyzer")]
struct Cli {
    #[arg(long, default_value_os_t = default_db_path())]
    db: PathBuf,

    #[command(subcommand)]
    command: Commands,
}

fn default_db_path() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join("keylogger").join("data").join("keylog.db")
}

#[derive(Subcommand)]
enum Commands {
    /// Start the keystroke capture daemon
    Capture,
    /// Stop the capture daemon
    Stop,
    /// Show capture daemon status
    Status,
    /// Run analysis and print a detailed report
    Analyze {
        #[arg(long)]
        session: Option<i64>,
        #[arg(long)]
        days: Option<u64>,
        /// Filter out keystrokes from non-typing windows (games, etc)
        #[arg(long)]
        typing_only: bool,
    },
    /// Show session history
    History {
        #[arg(long, default_value_t = 20)]
        limit: i64,
    },
    /// Start an adaptive practice session
    Practice {
        #[arg(long)]
        keys: Option<String>,
        #[arg(long, default_value_t = 50)]
        words: usize,
        #[arg(long)]
        drill: bool,
    },
    /// Export keystroke data
    Export {
        #[arg(long, default_value = "json")]
        format: String,
        #[arg(short, long)]
        output: Option<PathBuf>,
    },
    /// Show computer usage habits over time
    Habits {
        #[arg(long, default_value_t = 7)]
        days: u64,
    },
    /// Manage active window detection and filtering rules
    Windows {
        #[command(subcommand)]
        action: WindowsAction,
    },
    /// Internal: run the capture daemon (not user-facing)
    #[command(name = "_capture-daemon", hide = true)]
    CaptureDaemon,
}

#[derive(Subcommand)]
enum WindowsAction {
    /// Show detected windows and time spent in each
    List {
        #[arg(long, default_value_t = 7)]
        days: u64,
    },
    /// Mark a process as typing or non-typing
    Mark {
        pattern: String,
        /// Mark as non-typing (games, etc)
        #[arg(long)]
        exclude: bool,
        /// Mark as typing context
        #[arg(long)]
        include: bool,
        /// Which field to match: process_name or window_title
        #[arg(long, default_value = "process_name")]
        field: String,
    },
    /// Remove a window rule
    Unmark {
        pattern: String,
    },
    /// Show current window filtering rules
    Rules,
}

fn main() -> Result<()> {
    let cli = Cli::parse();

    match cli.command {
        Commands::Capture => {
            let status = daemon::start(&cli.db)?;
            if status.running {
                println!("Capture running (PID {})", status.pid.unwrap_or(0));
            } else {
                println!("Failed to start capture daemon.");
                if daemon::is_wsl() {
                    println!("Note: On WSL2, raw input capture requires an X11/Wayland display.");
                }
            }
        }
        Commands::Stop => {
            if daemon::stop() {
                println!("Capture stopped.");
            } else {
                println!("No capture daemon running.");
            }
        }
        Commands::Status => {
            let status = daemon::get_status();
            if status.running {
                println!("Running  PID: {}  Uptime: {:.0}s",
                    status.pid.unwrap_or(0),
                    status.uptime_seconds.unwrap_or(0.0));
            } else {
                println!("Not running. Start with 'keylog capture'.");
            }
        }
        Commands::Analyze { session, days, typing_only: _ } => {
            let db = Database::new(&cli.db)?;
            let since_ms = days.map(|d| {
                let now = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH).unwrap()
                    .as_secs_f64();
                (now - d as f64 * 86400.0) * 1000.0
            });
            let report = format_report(&db, session, since_ms);
            println!("{}", report);
        }
        Commands::History { limit } => {
            let db = Database::new(&cli.db)?;
            let sessions = db.get_sessions(limit)?;
            if sessions.is_empty() {
                println!("No sessions found.");
                return Ok(());
            }
            println!("{:<5} {:<22} {:<10} {:<8} {:<8} {}", "ID", "Start", "Duration", "Keys", "WPM", "Context");
            for s in &sessions {
                let wpm = keylog::analysis::metrics::compute_wpm(&db, Some(s.id), None);
                println!("{:<5} {:<22} {:<10} {:<8} {:<8.0} {}",
                    s.id,
                    &s.start_time[..s.start_time.len().min(19)],
                    s.end_time.as_ref().map(|_| "done").unwrap_or("active"),
                    s.total_keystrokes,
                    wpm,
                    s.context.as_deref().unwrap_or(""),
                );
            }
        }
        Commands::Practice { keys, words, drill } => {
            let db = Database::new(&cli.db)?;
            let target_keys: Option<Vec<String>> = keys.map(|k| k.split(',').map(|s| s.trim().to_string()).collect());

            let weak = target_keys.as_deref().or_else(|| {
                let pk = keylog::analysis::recommendations::get_practice_keys(&db, None, None, 8);
                if pk.is_empty() { None } else { Some(Box::leak(pk.into_boxed_slice()) as &[String]) }
            });

            let text = if drill {
                keylog::practice::generator::generate_drill_text(
                    weak.unwrap_or(&[]),
                    words,
                    None,
                )
            } else {
                keylog::practice::generator::generate_practice_text(
                    weak,
                    None,
                    words,
                    None,
                )
            };
            println!("Practice text ({} words):\n\n{}", words, text);
            println!("\n(Interactive practice session not yet implemented in Rust build)");
        }
        Commands::Habits { days } => {
            let db = Database::new(&cli.db)?;
            let report = keylog::analysis::habits::compute_habit_report(&db, days, None)?;

            if report.days.is_empty() {
                println!("No activity data found. Start capture with 'keylog capture'.");
                return Ok(());
            }

            println!("=== Usage Habits (last {} days) ===\n", days);
            println!("  Days:           {:>10}", report.days.len());
            println!("  Active:         {:>10.1}h/day avg", report.avg_daily_active_hours);
            println!("  Peak Hour:      {:>10}:00", report.peak_hour);
            if !report.most_used_app.is_empty() {
                println!("  Top App:        {:>10}", report.most_used_app);
            }
            println!();
            println!("  Keystrokes:     {:>10}", report.total_keystrokes);
            println!("  Mouse Clicks:   {:>10}", report.total_clicks);
            println!("  Scroll (lines): {:>10}", report.total_scrolls);
            println!("  Mouse Distance: {:>10.0} px", report.total_distance_px);
            println!("  Active Time:    {:>10.1}h", report.total_active_ms / 3_600_000.0);
            println!("  Idle Time:      {:>10.1}h", report.total_idle_ms / 3_600_000.0);
            println!("  Switches/hr:    {:>10.1}", report.window_switches_per_hour);

            if !report.days.is_empty() {
                println!("\n  Daily Breakdown:");
                println!("  {:<12} {:>8} {:>8} {:>8} {:>8} {:>10} {:>8}",
                    "Date", "Active", "Keys", "Clicks", "Scrolls", "Distance", "Switches");
                for d in &report.days {
                    let active_str = format!("{:.1}h", d.total_active_hours());
                    println!("  {:<12} {:>8} {:>8} {:>8} {:>8} {:>10.0} {:>8}",
                        d.date, active_str, d.keystrokes, d.mouse_clicks,
                        d.mouse_scrolls, d.mouse_distance_px, d.window_switches);
                }
            }

            // Top apps
            let mut app_totals: std::collections::HashMap<String, (f64, i64, i64)> = std::collections::HashMap::new();
            for d in &report.days {
                for app in &d.top_apps {
                    let entry = app_totals.entry(app.process_name.clone()).or_insert((0.0, 0, 0));
                    entry.0 += app.total_ms;
                    entry.1 += app.keystrokes;
                    entry.2 += app.clicks;
                }
            }
            if !app_totals.is_empty() {
                let mut sorted_apps: Vec<_> = app_totals.into_iter().collect();
                sorted_apps.sort_by(|a, b| b.1.0.partial_cmp(&a.1.0).unwrap());
                println!("\n  Top Applications:");
                for (i, (name, (ms, keys, clicks))) in sorted_apps.iter().take(10).enumerate() {
                    let hours = ms / 3_600_000.0;
                    println!("    {}. {:<25} {:.1}h  {} keys  {} clicks",
                        i + 1, name, hours, keys, clicks);
                }
            }
        }
        Commands::Windows { action } => {
            let db = Database::new(&cli.db)?;
            match action {
                WindowsAction::List { days } => {
                    let since_ms = {
                        let now = std::time::SystemTime::now()
                            .duration_since(std::time::UNIX_EPOCH).unwrap()
                            .as_secs_f64();
                        (now - days as f64 * 86400.0) * 1000.0
                    };
                    let summary = db.get_window_summary(Some(since_ms))?;
                    let rules = db.get_window_rules()?;

                    if summary.is_empty() {
                        println!("No window activity recorded yet.");
                    } else {
                        println!("{:<30} {:>10} {:>10}  {}", "Process", "Time", "Segments", "Status");
                        for row in &summary {
                            let name = row.process_name.as_deref().unwrap_or("(unknown)");
                            let total_s = row.total_ms / 1000.0;
                            let time_str = if total_s >= 3600.0 {
                                format!("{:.1}h", total_s / 3600.0)
                            } else if total_s >= 60.0 {
                                format!("{:.0}m", total_s / 60.0)
                            } else {
                                format!("{:.0}s", total_s)
                            };
                            let status = rules.iter().find_map(|r| {
                                if name.to_lowercase().contains(&r.pattern.to_lowercase()) {
                                    Some(if r.is_typing { "typing" } else { "excluded" })
                                } else {
                                    None
                                }
                            }).unwrap_or("");
                            println!("{:<30} {:>10} {:>10}  {}", name, time_str, row.segments, status);
                        }
                    }
                }
                WindowsAction::Mark { pattern, exclude, include, field } => {
                    if !exclude && !include {
                        println!("Specify --exclude or --include");
                    } else {
                        let is_typing = include || !exclude;
                        db.add_window_rule(&pattern, is_typing, &field)?;
                        let label = if is_typing { "typing" } else { "excluded" };
                        println!("Rule added: {} contains '{}' -> {}", field, pattern, label);
                    }
                }
                WindowsAction::Unmark { pattern } => {
                    if db.remove_window_rule(&pattern)? {
                        println!("Rule removed: '{}'", pattern);
                    } else {
                        println!("No rule found for '{}'", pattern);
                    }
                }
                WindowsAction::Rules => {
                    let rules = db.get_window_rules()?;
                    if rules.is_empty() {
                        println!("No rules configured. Use 'keylog windows mark' to add rules.");
                    } else {
                        println!("{:<30} {:<15} {}", "Pattern", "Field", "Status");
                        for r in &rules {
                            let status = if r.is_typing { "typing" } else { "excluded" };
                            println!("{:<30} {:<15} {}", r.pattern, r.match_field, status);
                        }
                    }
                }
            }
        }
        Commands::Export { format, output } => {
            let db = Database::new(&cli.db)?;
            let events = db.get_press_events(None, None)?;
            if events.is_empty() {
                println!("No data to export.");
                return Ok(());
            }

            let data = if format == "csv" {
                let mut lines = vec!["session_id,key,key_code,event_type,timestamp_ms".to_string()];
                for e in &events {
                    lines.push(format!("{},{},{},{},{}", e.session_id, e.key,
                        e.key_code.map(|c| c.to_string()).unwrap_or_default(),
                        e.event_type, e.timestamp_ms));
                }
                lines.join("\n")
            } else {
                serde_json::to_string_pretty(&events.iter().map(|e| {
                    serde_json::json!({
                        "session_id": e.session_id,
                        "key": e.key,
                        "key_code": e.key_code,
                        "event_type": e.event_type,
                        "timestamp_ms": e.timestamp_ms,
                    })
                }).collect::<Vec<_>>())?
            };

            match output {
                Some(path) => {
                    std::fs::write(&path, &data)?;
                    println!("Exported {} events to {}", events.len(), path.display());
                }
                None => println!("{}", data),
            }
        }
        Commands::CaptureDaemon => {
            daemon::capture_main(&cli.db)?;
        }
    }

    Ok(())
}
