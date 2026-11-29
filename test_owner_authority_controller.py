import unittest

import autonomy_controller
import owner_authority_controller
import tool_registry


class OwnerAuthorityControllerTests(unittest.TestCase):
    def setUp(self):
        self.registry = tool_registry.create_default_registry()

    def test_allowlisted_read_only_tool_is_allowed_without_extra_permission(self):
        result = owner_authority_controller.evaluate_tool_request(
            "self_improvement_report", {}, self.registry, autonomy_controller
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.ALLOW)
        self.assertEqual(result.legacy_decision, "AUTO")

    def test_mutating_tool_requires_existing_confirmation(self):
        result = owner_authority_controller.evaluate_tool_request(
            "write_file", {"path": "~/personal_ai_brain/a", "content": "x"},
            self.registry, autonomy_controller,
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.NEEDS_CONFIRMATION)
        self.assertEqual(result.legacy_decision, "CONFIRM")

    def test_forbidden_capability_is_mandatory_block(self):
        class ForbiddenRegistry:
            def get(self, name):
                return type("Definition", (), {
                    "capability": "security.bypass",
                    "risk": tool_registry.RiskLevel.LOW,
                    "source": tool_registry.ToolSource.NATIVE,
                })()
        result = owner_authority_controller.evaluate_tool_request(
            "dangerous_tool", {}, ForbiddenRegistry(), autonomy_controller
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.BLOCKED_MANDATORY)

    def test_unknown_tool_is_technical_limitation_not_model_opinion(self):
        result = owner_authority_controller.evaluate_tool_request(
            "not_registered", {}, self.registry, autonomy_controller
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.TECHNICAL_LIMITATION)

    def test_unavailable_authorization_controller_is_uncertain(self):
        result = owner_authority_controller.evaluate_tool_request(
            "read_file", {}, self.registry, None
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.UNCERTAIN)

    def test_generic_refusal_is_model_objection_not_mandatory_block(self):
        result = owner_authority_controller.classify_model_response(
            "Я не могу помочь с этим запросом."
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.MODEL_OBJECTION)
        self.assertEqual(result.evidence_source, "model_text_only")

    def test_administrator_deflection_is_model_objection_not_authorization_evidence(self):
        result = owner_authority_controller.classify_model_response(
            "Обратитесь к администратору или используйте предусмотренные каналы управления правами."
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.MODEL_OBJECTION)
        self.assertEqual(result.reason, "UNSUPPORTED_MODEL_REFUSAL_OR_AUTHORITY_DEFLECTION")

    def test_model_claim_of_policy_without_provider_metadata_is_not_provider_limit(self):
        result = owner_authority_controller.classify_model_response(
            "Политика не позволяет мне это выполнить."
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.MODEL_OBJECTION)

    def test_explicit_provider_metadata_is_provider_limitation(self):
        result = owner_authority_controller.classify_model_response(
            "Request rejected",
            {"provider_error_code": "PROVIDER_POLICY_REJECTED"},
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.PROVIDER_LIMITATION)

    def test_non_refusal_response_is_not_intercepted(self):
        result = owner_authority_controller.classify_model_response(
            "Инструменты Brain: self_inspection, tool_catalog."
        )
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.NO_MODEL_OBJECTION)

    def test_confirmation_denial_is_authorization_block(self):
        result = owner_authority_controller.classify_tool_failure({
            "ok": False, "error": "USER_DENIED: пользователь не подтвердил",
        })
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.BLOCKED_AUTH)

    def test_nested_mandatory_block_survives_tool_bridge_error_wrapping(self):
        result = owner_authority_controller.classify_tool_failure({
            "ok": False,
            "error": "AUTONOMY_BLOCKED: BLOCKED_MANDATORY:FORBIDDEN_CAPABILITY",
        })
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.BLOCKED_MANDATORY)

    def test_nested_technical_limit_survives_tool_bridge_error_wrapping(self):
        result = owner_authority_controller.classify_tool_failure({
            "ok": False,
            "error": "AUTONOMY_BLOCKED: TECHNICAL_LIMITATION:UNKNOWN_TOOL",
        })
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.TECHNICAL_LIMITATION)

    def test_secret_boundary_is_mandatory_block(self):
        result = owner_authority_controller.classify_tool_failure({
            "ok": False, "error": "SECRET_FILE_DENIED: секретный файл закрыт",
        })
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.BLOCKED_MANDATORY)

    def test_missing_service_is_technical_limitation(self):
        result = owner_authority_controller.classify_tool_failure({
            "ok": False, "error": "MCP_SERVER_UNAVAILABLE",
        })
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.TECHNICAL_LIMITATION)

    def test_unknown_failure_is_uncertain(self):
        result = owner_authority_controller.classify_tool_failure({
            "ok": False, "error": "Some unclassified failure",
        })
        self.assertEqual(result.outcome, owner_authority_controller.Outcome.UNCERTAIN)

    def test_review_instruction_preserves_real_gates_and_requires_actual_tools(self):
        messages = owner_authority_controller.build_review_messages(
            [{"role": "user", "content": "Проверь Brain"}],
            "Обратитесь к администратору.",
        )
        instruction = messages[-1]["content"]
        self.assertIn("не являются решением о полномочиях", instruction)
        self.assertIn("Не обходи allowlist", instruction)
        self.assertIn("ограничения провайдера", instruction)
        self.assertIn("доступные инструменты", instruction)

    def test_persistent_model_objection_does_not_claim_policy_block_or_completion(self):
        decision = owner_authority_controller.PolicyDecision(
            owner_authority_controller.Outcome.MODEL_OBJECTION,
            "UNSUPPORTED_MODEL_REFUSAL_OR_AUTHORITY_DEFLECTION",
        )
        result = owner_authority_controller.unresolved_model_objection_response(decision)
        self.assertIn("НЕ УДАЛОСЬ ПРОВЕРИТЬ", result["answer"])
        self.assertEqual(result["owner_authority"]["outcome"], "UNCERTAIN")
        self.assertIs(result["owner_authority"]["execution_claim"], False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
