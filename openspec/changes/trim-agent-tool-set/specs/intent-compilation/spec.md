# Intent Compilation Specification (delta)

## MODIFIED Requirements

### Requirement: The user's agent is the model

Anvilate SHALL ship no language model, run no inference, and hold no API key. Prose is turned into a Design Spec by the user's own agent (any MCP client) driving Anvilate's local MCP server: the agent writes the candidate document, and `run_validation` (or `build_part`, before a build) validates it through the same front door every spec passes, refusing a document that is not a Design Spec with each problem's path and remedy. The server SHALL give the agent, in its `initialize` instructions, the identifiers that exist (materials, components, element screens and their required fields) and the rules for stating a requirement, generated from the live databases. The Spec IR contract MUST NOT depend on which agent or model wrote the document.

#### Scenario: Any agent, same contract

- **WHEN** two different MCP agents write a spec for the same request
- **THEN** both documents are validated and screened by the same deterministic code, and neither agent's model is called by Anvilate

#### Scenario: The agent is told what exists

- **WHEN** an MCP client initializes the server
- **THEN** the instructions list every bundled material and component identifier and every element screen with its required fields and the values each closed-set field accepts, so the agent copies identifiers rather than recalling them
