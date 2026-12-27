# Check what a reviewer will receive

The guard searches plain text on your machine. It makes no network calls,
writes no files and logs no matches. Treat it as a second look at a draft.
Only send material you are allowed to share with the selected reviewer.

## Try it locally

```python
from pareja.guard import findings, redact

draft = "Ask user@team.test about Project Cedar."
terms = ["Project Cedar"]

print(findings(draft, terms))
# ['email', 'blocked_term']
print(redact(draft, terms))
# Ask [REDACTED:email] about [REDACTED:blocked_term].
```

`findings` returns each category once, in the order below. An empty list
means the rules found no match. `redact` produces a **draft for manual
review**. Read it before sharing. All unmatched text stays in the output.

| Category | Examples of what the rule looks for |
| --- | --- |
| `email` | Common addresses with dotted domains. The three example domains (`example.com`, `example.org`, `example.net`), their subdomains and names ending in `.invalid` are allowed. |
| `secret` | Common provider key prefixes, JWT-like strings, bearer and HTTP Basic credentials, URL logins, some key and password assignments and PEM private keys. |
| `iban` | Country prefix, check digits and a matching account length for a [set of countries](../pareja/guard.py). Includes Spanish accounts and some lettered formats. |
| `spanish_id` | A Spanish DNI or NIE, including common spacing and punctuation. |
| `spanish_phone` | Nine digits starting with 6, 7, 8 or 9. Also handles common grouping, `+34` and `0034`. |
| `blocked_term` | Literal, case-insensitive substrings you provide. Useful for client names, internal hostnames and project names. |

Use synthetic examples such as `dev@example.org` in public issues. For a
test that must trigger the email rule, use a reserved test address such as
`dev@lab.test`. Keep your real list of blocked terms outside version control.

## What gets replaced

- Matching folds case, normalizes compatibility forms and decimal digits,
  and ignores Unicode format controls such as zero-width spaces. Replacements
  use positions in the original text so unrelated formatting stays intact.
- A term may match inside a word. Leading and trailing whitespace is trimmed.
  Blank terms are ignored. Characters such as `*` and `[` are literal.
- Overlapping matches from different categories become one
  `[REDACTED:mixed]` marker. A PEM key with a missing closing line is masked
  through the end of the draft.
- Check digits are not validated. A transcription error can still reveal
  personal information. A numeric constant can also resemble a phone number.

## Limits

The rules can miss names, postal addresses, non-Spanish phone numbers,
unrecognized or short secrets, unusual address syntax, differently grouped
IDs and values split across messages. They do not decode attachments, URLs
or Base64. Formatting tricks and look-alike characters can defeat matching.
Custom terms apply to the supplied string only. Changes in spelling, spacing
or accents may need extra terms.

Prefer a small, synthetic reproduction over redacting a whole log. Review
terminal history, saved reports, command arguments and reviewer-side storage
separately. The guard cannot recall data already sent to a service or fix a
credential leak. If a real secret escapes, revoke or rotate it at its source.
