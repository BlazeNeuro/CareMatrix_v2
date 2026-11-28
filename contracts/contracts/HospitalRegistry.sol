// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/**
 * @title HospitalRegistry
 * @notice Permissioned registry of verified hospital nodes. Stores only pseudonymous
 *         bytes32 hashes (no hospital PII or patient data on-chain).
 */
contract HospitalRegistry is AccessControl, ReentrancyGuard {
    struct HospitalRecord {
        bool verified;
        bytes32 registrationHash;
        uint256 verifiedAt;
        uint256 removedAt;
    }

    mapping(bytes32 => HospitalRecord) private _hospitals;

    event HospitalVerified(
        bytes32 indexed hospitalId,
        bytes32 registrationHash,
        address indexed actor,
        uint256 timestamp
    );

    event HospitalRemoved(
        bytes32 indexed hospitalId,
        address indexed actor,
        uint256 timestamp
    );

    constructor(address admin) {
        require(admin != address(0), "Invalid admin");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    function addHospital(
        bytes32 hospitalId,
        bytes32 registrationHash
    ) external onlyRole(DEFAULT_ADMIN_ROLE) nonReentrant {
        require(hospitalId != bytes32(0), "Empty hospitalId");
        require(registrationHash != bytes32(0), "Empty registrationHash");

        _hospitals[hospitalId] = HospitalRecord({
            verified: true,
            registrationHash: registrationHash,
            verifiedAt: block.timestamp,
            removedAt: 0
        });

        emit HospitalVerified(hospitalId, registrationHash, msg.sender, block.timestamp);
    }

    function removeHospital(
        bytes32 hospitalId
    ) external onlyRole(DEFAULT_ADMIN_ROLE) nonReentrant {
        require(_hospitals[hospitalId].verified, "Hospital not verified");

        _hospitals[hospitalId].verified = false;
        _hospitals[hospitalId].removedAt = block.timestamp;

        emit HospitalRemoved(hospitalId, msg.sender, block.timestamp);
    }

    function isVerified(bytes32 hospitalId) external view returns (bool) {
        return _hospitals[hospitalId].verified;
    }

    function getHospital(
        bytes32 hospitalId
    )
        external
        view
        returns (
            bool verified,
            bytes32 registrationHash,
            uint256 verifiedAt,
            uint256 removedAt
        )
    {
        HospitalRecord memory rec = _hospitals[hospitalId];
        return (rec.verified, rec.registrationHash, rec.verifiedAt, rec.removedAt);
    }
}
