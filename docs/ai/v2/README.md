# Sharks Billiard AI V2 · Claude Desktop

Start here for a proposed rebuild. The [complete master prompt](master.md) contains the project brief, evidence rules, design decisions, build sequence and QA scenarios. All project paths are relative to the GitHub branch `rafael/local-training`.

## Start a new Claude Desktop chat

Connect the GitHub repository if available. Paste the following message. If Claude can read only the default branch, attach the master prompt as text and give it access to the training branch or its exact commit. The prompt works independently of prior conversations.

> Use the GitHub connection in Claude Desktop to open cartscode/billiard-ai on branch rafael/local-training. Read docs/ai/v2/master.md in full and follow it as my redevelopment brief. Start with Phases 0–2. Recommend the best repository strategy, technology, models, operator workflow and deployment yourself. I have no local files available to this session. Verify the current source, show me the first working milestone you recommend and give me one implementation approval decision. Do not change code or start training yet.

## Expected first response

Claude should give you an operator-friendly model briefing, a comparison of the two branches, a recommendation on where V2 belongs, a concrete system design, sketches of the essential screens, a prioritized backlog and acceptance tests for one working milestone. It should flag missing evidence. It should recommend a course of action without asking you to select a framework or model from a long list.

## Phase messages

Use only the message for the next stage you want. In a new chat, attach or paste the last checkpoint and any approved decisions. Replace bracketed fields before granting permission.

### 0–1 · Audit the source and models

> Follow docs/ai/v2/master.md on rafael/local-training in cartscode/billiard-ai. Complete Phases 0–1 against a pinned SHA. Trace three shots through the code. Prioritize the failures most likely to change a real match result. Separate measured evidence, historical reports and untested hypotheses. Return a checkpoint without changes.

### 2 · Choose the design

> Use the attached audit and Phase 2 of the master prompt. Recommend one repository strategy, product structure, architecture, stack, camera setup and release plan. Give me the tradeoffs, wireframes and first testable milestone. Name the exact source and destination in your proposed approval sentence. Stay read-only.

### 3 · Approve one implementation milestone

> I approve [milestone] from [source SHA] in [owner/repository and feature branch]. You may [create this branch and commit there / provide patches only]. Follow Phase 3. Build the smallest working path through operator review, scoring, overlay and export. Test it where possible. No training, promotion, merging or deployment. Return a checkpoint and the precise diff or commit.

### 4 · Finish the approved workflows

> Resume from the verified checkpoint. Implement the following additional approved items in the same isolated destination: [backlog IDs]. Follow Phase 4. Preserve manual operation, corrections and stream continuity. Include regression tests, migration, rollback and a runnable handoff. No training, promotion, merging or deployment.

### 5 · Decide whether training is justified

> Complete the Phase 5 experiment design for the highest-impact model error. Separate software defects from model errors. Show the data inventory, grouped splits, expected costs, baseline, one controlled change, acceptance criteria and rollback. Return the training proposal only. Do not launch a run.

### 6 · Recheck the build

> Audit [destination branch and SHA] using Phase 6. Run the three QA scenarios in an isolated environment if available. Do not change the build. For each unrun check provide an executable test or manual verification procedure. Challenge every readiness claim and give me the smallest remaining venue test.

## Resume after a context limit

> Read the master prompt at cartscode/billiard-ai, branch rafael/local-training, docs/ai/v2/master.md. Here is my last checkpoint and approved scope: [paste checkpoint and approval]. Compare the recorded SHAs with current GitHub state. Recheck any affected assumptions and continue from the next unfinished step. Keep the same destination and authorization limits. Report any uncertainty instead of assuming prior chat memory.
