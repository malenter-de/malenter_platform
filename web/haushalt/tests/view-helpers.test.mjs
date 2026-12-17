// Unit tests for view-helpers role-to-glossary mapping.

import assert from "node:assert/strict";
import { test } from "node:test";
import { collectRoleGlossaryIds, roleToGlossaryId } from "../src/lib/view-helpers.ts";

test("carryover role does not map to the commitment glossary term", () => {
	assert.equal(roleToGlossaryId("commitment"), "verpflichtungsermaechtigung");
	assert.equal(roleToGlossaryId("carryover"), null);
	assert.deepEqual(collectRoleGlossaryIds(["actual", "carryover", "updated_plan"]), ["ist-ergebnis", "ansatz"]);
});
