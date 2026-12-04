// A made-up suite, recorded for tests/fixtures/verification/node_shape.xml (#71).
// Node's JUnit reporter writes each top-level test's <testcase> directly under
// <testsuites>, with classname="test" and the test file's absolute path in file=.
import assert from "node:assert";
import test from "node:test";

test("the lamp is lit [verifies: lighthouse:FR-1]", () => {});

test("the lamp turns [verifies: lighthouse:FR-2]", () => {
  assert.strictEqual("dark", "lit");
});
