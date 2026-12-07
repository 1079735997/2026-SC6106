// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

contract simpleVote {

    uint public yes = 0;
    uint public no = 0;

    function voteYes() public {
        yes = yes + 1;
    }

    function voteNo() public {
        no = no + 1;
    }

    function result() public view returns (uint, uint) {
        return (no, yes);}}