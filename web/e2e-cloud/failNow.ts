import type { Reporter, TestCase, TestResult } from '@playwright/test/reporter';

/** Prints each failure's error the moment its test ends. The list reporter keeps every error for
 * its summary at the very end, so a shard stopped by its time limit used to say which tests failed
 * but never why. */
const LINES = 24;

export default class FailNow implements Reporter {
  onTestEnd(test: TestCase, result: TestResult) {
    if (result.status === test.expectedStatus || result.status === 'skipped') return;
    const where = `${test.location.file.replace(/^.*[\\/]e2e-cloud[\\/]/, 'e2e-cloud/')}:${test.location.line}`;
    const error = result.errors[0];
    // plain text: drop the terminal colour codes the error carries
    const text = (error?.message ?? error?.value ?? result.status).replace(/\u001b\[[0-9;]*m/g, '');
    const snippet = (error?.snippet ?? '').replace(/\u001b\[[0-9;]*m/g, '');
    const body = [...text.split('\n').slice(0, LINES), ...snippet.split('\n').filter((line) => line.includes('>'))];
    console.log(`FAIL-NOW ${where} › ${test.title}${result.retry ? ` (retry ${result.retry})` : ''}\n  ${body.join('\n  ')}`);
  }
}
