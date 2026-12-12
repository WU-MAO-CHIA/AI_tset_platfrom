from dataclasses import dataclass


@dataclass(frozen=True)
class Stage:
    name: str
    instructions: str
    script: str
    variables: tuple[str, ...]
    outputs: tuple[str, ...] = ()
    kind: str = "linux"


@dataclass(frozen=True)
class Template:
    name: str
    description: str
    stages: tuple[Stage, ...]
    reconciliation: dict | None = None

    @property
    def requires_windows(self) -> bool:
        return any(stage.kind == "windows" for stage in self.stages)


TEMPLATES = {
    "order-erp": Template(
        name="訂單跨系統驗收",
        description="Web 接單、Windows ERP 審核、Web 回查與狀態對帳。",
        stages=(
            Stage(
                "Web 建立訂單",
                "開啟測試訂單頁，建立訂單並傳遞訂單編號。",
                """*** Settings ***
Library    Browser
Library    ${CURDIR}/../libs/WorkflowOutputLibrary.py
Test Teardown    Run Keyword And Ignore Error    Close Browser

*** Test Cases ***
建立測試訂單
    New Browser    chromium    headless=${True}
    New Page    ${ORDER_CREATE_URL}
    Click    ${ORDER_CREATE_BUTTON}
    ${order_id}=    Get Text    ${ORDER_ID_ELEMENT}
    Should Match Regexp    ${order_id}    ^[-A-Za-z0-9_]+$
    Set Workflow Output    ORDER_ID    ${order_id}
""",
                ("ORDER_CREATE_URL", "ORDER_CREATE_BUTTON", "ORDER_ID_ELEMENT"),
                outputs=("ORDER_ID",),
            ),
            Stage(
                "Windows ERP 審核",
                "開啟受測 ERP，使用訂單編號查詢並審核，確認批准後傳遞 ERP 狀態。",
                """*** Settings ***
Library    FlaUILibrary
Library    ${CURDIR}/../libs/WorkflowOutputLibrary.py
Test Teardown    Run Keyword And Ignore Error    Close Application By Name    ${ERP_PROCESS_NAME}

*** Test Cases ***
審核測試訂單
    Launch Application    ${ERP_APP_PATH}
    Wait Until Element Exist    ${ERP_ORDER_INPUT}
    Press Key    t'${ORDER_ID}'    ${ERP_ORDER_INPUT}
    Click    ${ERP_SEARCH_BUTTON}
    Wait Until Element Exist    ${ERP_APPROVE_BUTTON}
    Click    ${ERP_APPROVE_BUTTON}
    Wait Until Element Exist    ${ERP_APPROVED_ELEMENT}
    Set Workflow Output    ERP_STATE    approved
""",
                ("ERP_APP_PATH", "ERP_PROCESS_NAME", "ERP_ORDER_INPUT", "ERP_SEARCH_BUTTON",
                 "ERP_APPROVE_BUTTON", "ERP_APPROVED_ELEMENT"),
                outputs=("ERP_STATE",),
                kind="windows",
            ),
            Stage(
                "Web 回查訂單狀態",
                "使用同一筆訂單編號回查 Web 並傳遞狀態，清單完成時與 ERP 狀態對帳。",
                """*** Settings ***
Library    Browser
Library    ${CURDIR}/../libs/WorkflowOutputLibrary.py
Test Teardown    Run Keyword And Ignore Error    Close Browser

*** Test Cases ***
查詢審核後狀態
    ${query}=    Evaluate    urllib.parse.urlencode({'id': $ORDER_ID})    modules=urllib.parse
    New Browser    chromium    headless=${True}
    New Page    ${ORDER_LOOKUP_URL}?${query}
    ${status}=    Get Text    ${ORDER_STATE_ELEMENT}
    Set Workflow Output    WEB_STATE    ${status}
""",
                ("ORDER_LOOKUP_URL", "ORDER_STATE_ELEMENT"),
                outputs=("WEB_STATE",),
            ),
        ),
        reconciliation={"checks": [{
            "label": "訂單狀態", "left_variable": "ERP_STATE", "right_source": "workflow",
            "right_field": "WEB_STATE", "compare_as": "text",
        }]},
    ),
    "auth-fixtures": Template(
        name="登入與驗證情境",
        description="向受控測試端點驗證成功、錯誤、逾時與鎖定四種情境。",
        stages=(Stage(
            "驗證登入情境",
            "由應用程式的測試端點選取固定情境，驗證服務回傳的結果。",
            """*** Settings ***
Test Template    Check Scenario Outcome

*** Test Cases ***
驗證成功        success    verified
驗證失敗        invalid    rejected
驗證逾時        expired    expired
帳號鎖定        locked     locked

*** Keywords ***
Check Scenario Outcome
    [Arguments]    ${scenario}    ${expected}
    ${request}=    Evaluate    urllib.request.Request($AUTH_TEST_ENDPOINT, data=json.dumps({'scenario': $scenario}).encode(), headers={'Content-Type': 'application/json'}, method='POST')    modules=urllib.request,json
    ${response}=    Evaluate    urllib.request.urlopen($request, timeout=10)    modules=urllib.request
    TRY
        ${body}=    Call Method    ${response}    read    ${65536}
        ${result}=    Evaluate    json.loads($body)    modules=json
        Should Be Equal    ${result}[status]    ${expected}
    FINALLY
        Call Method    ${response}    close
    END
""",
            ("AUTH_TEST_ENDPOINT",),
        ),),
    ),
}
