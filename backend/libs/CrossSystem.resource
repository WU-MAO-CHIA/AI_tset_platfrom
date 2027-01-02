*** Settings ***
Library    RequestsLibrary
Library    ${CURDIR}/ReadOnlySQLite.py

*** Keywords ***
Get API Field
    [Documentation]    讀取 HTTP 200 JSON 物件的一個頂層欄位。
    [Arguments]    ${url}    ${field}
    ${response}=    RequestsLibrary.GET    ${url}    expected_status=200    timeout=10    allow_redirects=${False}
    ${payload}=    Set Variable    ${response.json()}
    RETURN    ${payload}[${field}]

Check Cross System Value
    [Documentation]    以畫面值為準，分別比對 API 與 SQL 的文字值，保留前導零。
    [Arguments]    ${web}    ${api}    ${database}
    FOR    ${value}    IN    ${web}    ${api}    ${database}
        IF    $value is None or str($value).strip() == ''
            Fail    跨系統比對缺少必要的值
        END
    END
    Should Be Equal As Strings    ${api}    ${web}    API 與畫面值不一致    values=False
    Should Be Equal As Strings    ${database}    ${web}    資料庫與畫面值不一致    values=False
