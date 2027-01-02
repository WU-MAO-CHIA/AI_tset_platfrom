*** Settings ***
Resource    ${CURDIR}/../libs/Acceptance.resource

*** Variables ***
${BASE_URL}    ${EMPTY}
${EXPECTED_ENV}    ${EMPTY}

*** Test Cases ***
服務狀態與環境識別
    [Tags]    acceptance    health
    Should Not Be Empty    ${BASE_URL}    請設定 BASE_URL
    Should Not Be Empty    ${EXPECTED_ENV}    請設定 EXPECTED_ENV
    Verify Service Environment    ${BASE_URL}/health    ${EXPECTED_ENV}
