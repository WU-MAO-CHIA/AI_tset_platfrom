*** Settings ***
Resource    ${CURDIR}/CrossSystem.resource

*** Keywords ***
Check API Field
    [Documentation]    確認 API 指定欄位有值且符合預期。
    [Arguments]    ${url}    ${field}    ${expected}
    ${actual}=    Get API Field    ${url}    ${field}
    Should Be True    $actual is not None and str($actual).strip() != ''    API 欄位缺值
    Should Be Equal As Strings    ${actual}    ${expected}    API 欄位與預期不符    values=False

Check API Against Database
    [Documentation]    使用綁定參數查詢單一欄位並與 API 比對。
    [Arguments]    ${url}    ${field}    ${sql}    @{parameters}
    ${expected}=    Query Test Value    ${sql}    @{parameters}
    Should Be True    $expected is not None and str($expected).strip() != ''    資料庫欄位缺值
    Check API Field    ${url}    ${field}    ${expected}

Verify Service Environment
    [Documentation]    檢查服務就緒狀態和部署環境，避免在錯誤站台執行。
    [Arguments]    ${url}    ${environment}
    Should Not Be Empty    ${environment}    請設定 EXPECTED_ENV
    ${response}=    RequestsLibrary.GET    ${url}    expected_status=200    timeout=10    allow_redirects=${False}
    ${payload}=    Set Variable    ${response.json()}
    Should Be Equal    ${payload}[status]    ok    服務未就緒
    Should Be Equal    ${payload}[environment]    ${environment}    受測環境不符
