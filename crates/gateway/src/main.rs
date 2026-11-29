//! gateway binary.

fn main() {
    if std::env::args().any(|a| a == "--version" || a == "-V") {
        println!("gateway {}", common::VERSION);
        return;
    }
    println!("gateway {}", common::VERSION);
}
