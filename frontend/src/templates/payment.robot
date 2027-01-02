*** Settings ***
Resource    ${CURDIR}/../libs/Acceptance.resource

*** Variables ***
${BASE_URL}    ${EMPTY}
${PAYMENT_ID}    ${EMPTY}
${EXPECTED_STATUS}    ${EMPTY}

*** Test Cases ***
金融付款狀態驗收
    [Tags]    acceptance    payment
    Should Not Be Empty    ${BASE_URL}    請設定 BASE_URL
    Should Not Be Empty    ${PAYMENT_ID}    請設定 PAYMENT_ID
    Should Not Be Empty    ${EXPECTED_STATUS}    請設定 EXPECTED_STATUS
    Check API Field    ${BASE_URL}/payments/${PAYMENT_ID}    status    ${EXPECTED_STATUS}
