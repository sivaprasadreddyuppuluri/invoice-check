# Where the sample data comes from

All companies, people and invoices here are made up. Prices, names, planted errors and the hidden instructions were written for this project. The following parts come from public sources whose licence allows reuse.

| Used here | Source | Licence | Changes |
|---|---|---|---|
| `invoices/bei-spiel-RE-20201121-508.pdf` | [Mustang project](https://github.com/ZUGFeRD/mustangproject), sample invoice RE-20201121/508, taken from the [ZUGFeRD corpus](https://github.com/ZUGFeRD/corpus) | [Apache 2.0](https://github.com/ZUGFeRD/corpus/blob/master/LICENSE) | None |
| Data inside `invoices/bei-spiel-2026-731-changed-data.pdf`, and the lines of that invoice | The same sample invoice | Apache 2.0 | New number and dates. A price, the totals and the bank account were changed on purpose |
| Lines of `invoices/muster-seminare-2026-0412.pdf` (seminar, room, travel, documents) | [KoSIT XRechnung test suite](https://github.com/itplr-kosit/xrechnung-testsuite), invoice 01.05a | [Apache 2.0](https://github.com/itplr-kosit/xrechnung-testsuite/blob/master/LICENSE) | New number, date, supplier and layout |
| Sections 4 to 6 of the three contracts | [Common Paper Professional Services Agreement 1.1](https://github.com/CommonPaper/PSA) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Shortened and rewritten in plain language. Common Paper has not reviewed or approved these versions |
| Font in the invoices | [Inter](https://rsms.me/inter/) | [SIL Open Font License 1.1](../src/invoice_check/static/fonts/Inter-LICENSE.txt) | None |

Bank accounts: the one on the invoices of Bei Spiel GmbH is the example account from the Mustang invoice. The others use a bank code that does not exist. Phone numbers come from the range that Germany reserves for films and examples.

`make_samples.py` creates the invoices and `expected.json`, which holds the right answer for every line.
