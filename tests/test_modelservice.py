"""文字复盘服务回归。所有服务响应来自本地测试替身，不使用真实密钥或额度。"""
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from backend import modelservice as service


class ModelServiceTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.local={"baseUrl":"http://127.0.0.1:11434/v1","model":"local-model"}
        self.remote={"baseUrl":"https://unit.invalid/v1","model":"remote-model","apiKey":"sample-test-only"}
        self.review={"outboundSummary":"已完成三组深蹲。","date":"2026-12-08","previewToken":"base-preview"}

    def test_local_keyless_configuration_and_profile_isolation(self):
        self.assertFalse(service.settings(self.db,1)["configured"])
        self.assertTrue(service.update(self.db,1,self.local)["configured"])
        self.assertFalse(service.settings(self.db,2)["configured"])
        self.assertFalse(service.clear(self.db,1)["configured"])

    @unittest.skipUnless(os.name=="nt","此项验证当前系统账户密钥保护")
    def test_key_is_protected_and_never_transferred_to_changed_destination(self):
        info=service.update(self.db,2,self.remote)
        self.assertTrue(info["hasKey"])
        self.assertNotIn("apiKey",info)
        cipher=self.db.execute("SELECT protected_key FROM model_services").fetchone()[0]
        self.assertNotIn(b"sample-test-only",cipher)
        self.assertEqual(b"sample-test-only",service._dpapi(cipher,False))
        self.assertTrue(service.update(self.db,2,{"model":"changed","apiKey":""})["hasKey"])
        self.assertFalse(service.update(self.db,2,{"baseUrl":"https://another.invalid/v1"})["hasKey"])

    def test_credentials_cannot_be_embedded_in_address_or_exposed_over_insecure_remote_transport(self):
        for url in ["http://unit.invalid/v1","https://user:password@unit.invalid/v1",
                    "https://unit.invalid/v1?key=test","https://unit.invalid/v1#token","http://127.0.0.1.invalid/v1"]:
            with self.subTest(url=url),self.assertRaises(ValueError):
                service.update(self.db,1,{"baseUrl":url,"model":"example"})

    def test_consent_and_exact_preview_needed_before_any_outbound_call(self):
        service.update(self.db,1,self.local)
        preview=service.bind_review(self.db,1,self.review)
        with patch.object(service,"_completion") as outbound:
            for confirm in (False,None,1,"true"):
                with self.subTest(confirm=confirm),self.assertRaises(ValueError):
                    service.test(self.db,1,{"confirm":confirm})
                with self.assertRaises(ValueError):
                    service.generate(self.db,1,{"confirm":confirm,"previewToken":preview["previewToken"]},preview)
            service.update(self.db,1,{"model":"new-model"})
            for new in [service.bind_review(self.db,1,self.review),
                        service.bind_review(self.db,1,{**self.review,"outboundSummary":"调整后的摘要。"}),
                        service.bind_review(self.db,2,self.review)]:
                with self.assertRaises(ValueError):
                    service.generate(self.db,1,{"confirm":True,"previewToken":preview["previewToken"]},new)
            outbound.assert_not_called()

    def test_fixed_connectivity_message_and_exact_confirmed_training_summary(self):
        service.update(self.db,1,self.local)
        preview=service.bind_review(self.db,1,self.review)
        with patch.object(service.http.client,"HTTPConnection") as factory:
            conn=factory.return_value
            resp=conn.getresponse.return_value
            resp.status=200
            resp.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
            self.assertTrue(service.test(self.db,1,{"confirm":True})["ok"])
            request=conn.request.call_args
            self.assertEqual(request.args,("POST","/v1/chat/completions"))
            self.assertNotIn("Authorization",request.kwargs["headers"])
            messages=json.loads(request.kwargs["body"])["messages"]
            self.assertEqual(len(messages),1)
            self.assertNotIn(self.review["outboundSummary"],str(messages))
            result=service.generate(self.db,1,{"confirm":True,"previewToken":preview["previewToken"],
                                               "text":"未预览的任意输入"},preview)
            self.assertEqual(result["text"],"ok")
            sent=json.loads(conn.request.call_args.kwargs["body"])
            self.assertEqual(sent["messages"][1]["content"],self.review["outboundSummary"])
            self.assertEqual(len(sent["messages"]),2)

    def test_redirect_and_error_do_not_forward_credentials_or_return_remote_diagnostics(self):
        with patch.object(service,"_dpapi",return_value=b"unit-secret"):
            service.update(self.db,1,self.remote)
            with patch.object(service.http.client,"HTTPSConnection") as factory:
                resp=factory.return_value.getresponse.return_value
                for code in (301,307,401,429,500):
                    factory.reset_mock()
                    resp.status=code
                    resp.read.return_value=b'unit-secret'
                    with self.assertRaises(ValueError) as e:
                        service.test(self.db,1,{"confirm":True})
                    self.assertNotIn("unit-secret",str(e.exception))
                    self.assertEqual(factory.call_count,1)
                    self.assertEqual(factory.return_value.request.call_count,1)
                    resp.read.assert_not_called()
                resp.status=200
                resp.read.return_value=b'{"choices":[{"message":{"content":"unit-secret"}}]}'
                review=service.bind_review(self.db,1,self.review)
                ans=service.generate(self.db,1,{"confirm":True,"previewToken":review["previewToken"]},review)
                self.assertNotIn("unit-secret",ans["text"])

    def test_invalid_and_oversize_responses_do_not_appear_in_error(self):
        service.update(self.db,1,self.local)
        with patch.object(service.http.client,"HTTPConnection") as factory:
            resp=factory.return_value.getresponse.return_value
            resp.status=200
            for body in (b'private service debug text',b"[]",b"x"*(service._MAX_RESPONSE+1)):
                resp.read.return_value=body
                with self.assertRaises(ValueError) as e:
                    service.test(self.db,1,{"confirm":True})
                self.assertNotIn("private",str(e.exception))


if __name__=="__main__":
    unittest.main()
