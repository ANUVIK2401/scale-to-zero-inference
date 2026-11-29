//! worker binary.

fn main() {
    if std::env::args().any(|a| a == "--version" || a == "-V") {
        println!("worker {}", common::VERSION);
        return;
    }
    println!("worker {}", common::VERSION);
}
