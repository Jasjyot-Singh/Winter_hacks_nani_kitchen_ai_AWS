package com.naniskitchen.ai

import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.sp

/** Remove markdown symbols so text-to-speech does not read "asterisk asterisk". */
fun stripMarkdown(src: String): String = src
    .replace(Regex("(?m)^\\s*#{1,6}\\s*"), "")
    .replace(Regex("(?m)^\\s*([-*_]\\s*){3,}$"), "")
    .replace(Regex("(?m)^\\s*[-*•]\\s+"), "")
    .replace(Regex("\\*\\*(.+?)\\*\\*"), "$1")
    .replace(Regex("(?<![\\w*])\\*(?!\\s)(.+?)(?<!\\s)\\*(?![\\w*])"), "$1")
    .replace(Regex("`([^`]*)`"), "$1")
    .replace(Regex("\\n{3,}"), "\n\n")
    .trim()

/** Light markdown -> styled text: headings and **bold** become bold, "-"/"*" lists become bullets, rules disappear. */
fun renderMarkdown(src: String): AnnotatedString = buildAnnotatedString {
    val lines = src.replace("\r", "").lines()
    var blank = 0
    lines.forEachIndexed { idx, raw ->
        var line = raw.trimEnd()
        if (line.isBlank()) { blank++; if (blank == 1 && length > 0) append("\n"); return@forEachIndexed }
        blank = 0
        if (Regex("^\\s*([-*_]\\s*){3,}$").matches(line)) return@forEachIndexed
        var headingLevel = 0
        Regex("^\\s*(#{1,6})\\s*(.*)$").matchEntire(line)?.let { headingLevel = 1; line = it.groupValues[2] }
        val bullet = Regex("^(\\s*)[-*•]\\s+(.*)$").matchEntire(line)
        if (bullet != null) { append("  •  "); line = bullet.groupValues[2] }
        if (headingLevel > 0) {
            withStyle(SpanStyle(fontWeight = FontWeight.ExtraBold, fontSize = 17.sp)) { appendInline(line) }
        } else appendInline(line)
        if (idx < lines.lastIndex) append("\n")
    }
}

private fun AnnotatedString.Builder.appendInline(text: String) {
    val re = Regex("\\*\\*(.+?)\\*\\*|(?<![\\w*])\\*(?!\\s)(.+?)(?<!\\s)\\*(?![\\w*])|`([^`]*)`")
    var last = 0
    for (m in re.findAll(text)) {
        append(text.substring(last, m.range.first))
        when {
            m.groups[1] != null -> withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(m.groupValues[1]) }
            m.groups[2] != null -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(m.groupValues[2]) }
            else -> append(m.groupValues[3])
        }
        last = m.range.last + 1
    }
    append(text.substring(last))
}
