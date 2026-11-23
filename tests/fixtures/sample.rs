//! Sample module used to exercise ctxdump.

use std::collections::HashMap;
use std::fmt;

/// A public configuration struct.
#[derive(Debug, Clone)]
pub struct Config {
    pub name: String,
    retries: u32,
}

impl Config {
    /// Create a config with defaults.
    pub fn new(name: &str) -> Self {
        let retries = 3;
        Config {
            name: name.to_string(),
            retries,
        }
    }

    fn validate(&self) -> bool {
        if self.name.is_empty() {
            return false;
        }
        self.retries > 0
    }

    pub fn name(&self) -> &str {
        &self.name
    }
}

impl fmt::Display for Config {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "Config({})", self.name)?;
        write!(f, " retries={}", self.retries)?;
        Ok(())
    }
}

pub trait Store {
    fn get(&self, key: &str) -> Option<String>;

    fn get_or_default(&self, key: &str) -> String {
        match self.get(key) {
            Some(v) => v,
            None => String::new(),
        }
    }
}

/// Internal helper, not part of the API.
#[inline]
fn helper(map: &HashMap<String, String>) -> usize {
    let mut total = 0;
    for (k, v) in map {
        total += k.len() + v.len();
    }
    total
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builds_config() {
        let c = Config::new("x");
        assert_eq!(c.name(), "x");
        assert!(c.validate());
    }
}