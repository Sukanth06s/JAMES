import React from "react";

// Normalizes collapsed inline numbered items / bullets (common in JSON-escaped LLM replies)
// into proper multi-line Markdown before rendering.
function normalizeMarkdown(rawText) {
    if (!rawText) return "";
    let text = String(rawText).replace(/\r\n/g, "\n");

    // Break inline numbered bold sections like "... 7. **Braking System**" onto new lines
    text = text.replace(/([^\n])\s+(?=\d+\.\s+\*\*)/g, "$1\n\n");
    // Break inline numbered items after sentence punctuation like "...system. 2. Next"
    text = text.replace(/([.!?])\s+(?=\d+\.\s+[A-Z*])/g, "$1\n\n");
    // Break inline " - " bullet items after bold headings or sentence endings
    text = text.replace(/(\*\*|[.!?:])\s+-\s+(?=[A-Z0-9`])/g, "$1\n- ");
    // Break collapsed single-line markdown table rows separated by "||" or "| |"
    text = text.replace(/\|\s*\|/g, "|\n|");

    return text;
}

// Renders inline formatting: **bold**, *italic*, and `code`.
function renderInline(text, keyPrefix) {
    const tokens = [];
    const regex = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g;
    let lastIndex = 0;
    let match;
    let idx = 0;

    while ((match = regex.exec(text)) !== null) {
        if (match.index > lastIndex) {
            tokens.push(text.slice(lastIndex, match.index));
        }
        const token = match[0];
        if (token.startsWith("`") && token.endsWith("`")) {
            tokens.push(
                <code key={`${keyPrefix}-c-${idx++}`} className="md-inline-code">
                    {token.slice(1, -1)}
                </code>
            );
        } else if (token.startsWith("**") && token.endsWith("**")) {
            tokens.push(
                <strong key={`${keyPrefix}-b-${idx++}`}>
                    {token.slice(2, -2)}
                </strong>
            );
        } else if (token.startsWith("*") && token.endsWith("*")) {
            tokens.push(
                <em key={`${keyPrefix}-i-${idx++}`}>
                    {token.slice(1, -1)}
                </em>
            );
        }
        lastIndex = regex.lastIndex;
    }

    if (lastIndex < text.length) {
        tokens.push(text.slice(lastIndex));
    }

    return tokens;
}

function FormattedMessage({ text }) {
    const normalized = normalizeMarkdown(text);
    const lines = normalized.split("\n");
    const blocks = [];
    let i = 0;

    while (i < lines.length) {
        const line = lines[i];
        const trimmed = line.trim();

        if (!trimmed) {
            i++;
            continue;
        }

        // Fenced code block ```
        if (trimmed.startsWith("```")) {
            const codeLines = [];
            i++;
            while (i < lines.length && !lines[i].trim().startsWith("```")) {
                codeLines.push(lines[i]);
                i++;
            }
            i++; // skip closing ```
            blocks.push(
                <pre key={`pre-${blocks.length}`} className="md-code-block">
                    <code>{codeLines.join("\n")}</code>
                </pre>
            );
            continue;
        }

        // Markdown table (| col | col |)
        if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
            const tableLines = [];
            while (i < lines.length && lines[i].trim().startsWith("|") && lines[i].trim().endsWith("|")) {
                tableLines.push(lines[i].trim());
                i++;
            }
            const parseRow = (rowStr) =>
                rowStr.slice(1, -1).split("|").map((c) => c.trim());
            const isSepRow = (rowStr) =>
                /^[\s|:-]+$/.test(rowStr);

            if (tableLines.length >= 2 && isSepRow(tableLines[1])) {
                const headers = parseRow(tableLines[0]);
                const bodyRows = tableLines.slice(2).filter((r) => !isSepRow(r)).map(parseRow);
                blocks.push(
                    <div key={`tbl-${blocks.length}`} className="md-table-wrap">
                        <table className="md-table">
                            <thead>
                                <tr>
                                    {headers.map((h, hIdx) => (
                                        <th key={`th-${hIdx}`}>{renderInline(h, `tbl-${blocks.length}-h-${hIdx}`)}</th>
                                    ))}
                                </tr>
                            </thead>
                            <tbody>
                                {bodyRows.map((cells, rIdx) => (
                                    <tr key={`tr-${rIdx}`}>
                                        {cells.map((c, cIdx) => (
                                            <td key={`td-${cIdx}`}>{renderInline(c, `tbl-${blocks.length}-r-${rIdx}-c-${cIdx}`)}</td>
                                        ))}
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                );
                continue;
            }
        }

        // Heading (#, ##, ###)
        const headingMatch = trimmed.match(/^(#{1,3})\s+(.*)$/);
        if (headingMatch) {
            const level = headingMatch[1].length;
            const Tag = level === 1 ? "h3" : level === 2 ? "h4" : "h5";
            blocks.push(
                <Tag key={`h-${blocks.length}`} className="md-heading">
                    {renderInline(headingMatch[2], `h-${blocks.length}`)}
                </Tag>
            );
            i++;
            continue;
        }

        // Unordered list (- or *)
        if (/^[-*]\s+/.test(trimmed)) {
            const items = [];
            while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
                items.push(lines[i].trim().replace(/^[-*]\s+/, ""));
                i++;
            }
            blocks.push(
                <ul key={`ul-${blocks.length}`} className="md-list">
                    {items.map((item, idx) => (
                        <li key={`li-${idx}`}>
                            {renderInline(item, `ul-${blocks.length}-${idx}`)}
                        </li>
                    ))}
                </ul>
            );
            continue;
        }

        // Ordered list (1. 2. ...) — preserve explicit start number across interrupted blocks
        const olMatch = trimmed.match(/^(\d+)\.\s+/);
        if (olMatch) {
            const firstNum = parseInt(olMatch[1], 10) || 1;
            const items = [];
            while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
                items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
                i++;
            }
            blocks.push(
                <ol key={`ol-${blocks.length}`} start={firstNum} className="md-list">
                    {items.map((item, idx) => (
                        <li key={`li-${idx}`}>
                            {renderInline(item, `ol-${blocks.length}-${idx}`)}
                        </li>
                    ))}
                </ol>
            );
            continue;
        }

        // Regular paragraph (group consecutive non-empty plain lines)
        const paraLines = [];
        while (
            i < lines.length &&
            lines[i].trim() !== "" &&
            !lines[i].trim().startsWith("```") &&
            !/^#{1,3}\s+/.test(lines[i].trim()) &&
            !/^[-*]\s+/.test(lines[i].trim()) &&
            !/^\d+\.\s+/.test(lines[i].trim())
        ) {
            paraLines.push(lines[i].trim());
            i++;
        }
        blocks.push(
            <p key={`p-${blocks.length}`} className="md-paragraph">
                {renderInline(paraLines.join(" "), `p-${blocks.length}`)}
            </p>
        );
    }

    return <div className="md-content">{blocks}</div>;
}

export default FormattedMessage;
