//! An example Rust implementation of AECS-1 1.2 (draft).
//!
//! The specification (`specs/AECS-1-ai-email-consumption.md`) is the only normative text.
//! This crate is one reading of it, checked against the conformance suite. Where the two
//! disagree, the specification is right.
//!
//! - [`address`]: address lists and which entries are mailboxes (§4.2).
//! - [`threading`]: Message-ID validity and extraction, `threadId` and its source (§5).
//! - [`dates`]: the `Date` grammar and UTC timestamps (§6).
//! - [`content`]: `clean`, `segments` and `forAI` (§4.3.1, §4.3.4, §4.3.5).
//! - [`html`]: text from HTML (§4.3.3).
//! - [`mime`]: headers, decoding and body selection (§4.2, §4.3.2).
//! - [`normalize()`]: raw octets to a `NormalizedEmail`, or an error when the header
//!   section is over the header-size bound.
//!
//! ```
//! use aecs_example::normalize;
//!
//! let raw = b"From: Sam <sam@example.com>\r\nMessage-ID: <r2@example.com>\r\n\
//!             In-Reply-To: <r1@example.com>\r\n\r\nSee you there\r\n";
//! let email = normalize(raw).expect("the header section is within bounds");
//! assert_eq!(email.thread_id, "r1@example.com");
//! assert_eq!(email.content.clean.as_deref(), Some("See you there"));
//! println!("{}", serde_json::to_string_pretty(&email).unwrap());
//! ```

pub mod address;
pub mod content;
pub mod dates;
mod entities;
mod hex;
pub mod html;
pub mod mime;
pub mod normalize;
pub mod threading;

pub use hex::sha256_hex;
pub use normalize::{
    normalize, normalize_with, NormalizeError, NormalizeOptions, NormalizedEmail, PRODUCER_NAME,
    SPEC_VERSION,
};
