use super::classification::ignored_package;

pub(super) fn filter_dix_output(output: &str) -> String {
    let mut report = String::new();
    for section in output.trim().split("\n\n") {
        if section.starts_with("<<< ") {
            continue;
        }

        let mut lines = section.lines();
        let group = lines.next().and_then(|line| line.split_whitespace().next());
        let Some(group @ ("CHANGED" | "ADDED" | "REMOVED")) = group else {
            report.push_str(section);
            report.push('\n');
            continue;
        };

        // dix includes system metadata in group counts. Count only visible rows.
        let rows: Vec<_> = lines
            .filter(|line| !line.split_whitespace().nth(1).is_some_and(ignored_package))
            .collect();
        if !rows.is_empty() {
            report.push_str(&format!(
                "{group} ({})\n{}\n\n",
                rows.len(),
                rows.join("\n")
            ));
        }
    }
    report
}

pub(super) fn filter_binary_diff_output(output: &str) -> String {
    let mut filtered = String::new();
    for line in output.lines() {
        if line.starts_with("Binary files ") && line.contains(" and ") && line.ends_with(" differ")
        {
            continue;
        }
        filtered.push_str(line);
        filtered.push('\n');
    }
    filtered
}

pub(super) fn normalize_store_paths(value: &str) -> String {
    const PREFIX: &str = "/nix/store/";
    let mut output = String::with_capacity(value.len());
    let mut remaining = value;
    while let Some(position) = remaining.find(PREFIX) {
        output.push_str(&remaining[..position]);
        let candidate = &remaining[position..];
        if let Some(end) = store_path_end(candidate) {
            output.push_str("/nix/store/<path>");
            remaining = &candidate[end..];
        } else {
            output.push_str(PREFIX);
            remaining = &candidate[PREFIX.len()..];
        }
    }
    output.push_str(remaining);
    output
}

fn store_path_end(candidate: &str) -> Option<usize> {
    const PREFIX: &str = "/nix/store/";
    let bytes = candidate.as_bytes();
    let hash_start = PREFIX.len();
    let hash_end = hash_start + 32;
    if bytes.len() <= hash_end
        || !bytes[hash_start..hash_end]
            .iter()
            .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit())
    {
        return None;
    }
    let name_start = if bytes.get(hash_end) == Some(&b'-') {
        hash_end + 1
    } else if bytes.get(hash_end..hash_end + 2) == Some(b"\\-") {
        hash_end + 2
    } else {
        return None;
    };
    // Stop at the first non-name byte so mount options and other adjacent
    // configuration survive normalization. Roff also escapes internal dashes.
    let mut end = name_start;
    while let Some(&byte) = bytes.get(end) {
        if byte.is_ascii_alphanumeric() || b"+-._?=".contains(&byte) {
            end += 1;
        } else if bytes[end..].starts_with(b"\\-") {
            end += 2;
        } else {
            break;
        }
    }
    (end > name_start).then_some(end)
}
