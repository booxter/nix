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
    let end = bytes[name_start..]
        .iter()
        .position(|byte| {
            matches!(
                byte,
                b'/' | b' ' | b'\t' | b'\r' | b'\n' | b'\'' | b'"' | b'<' | b'>'
            )
        })
        .map_or(bytes.len(), |offset| name_start + offset);
    (end > name_start).then_some(end)
}
