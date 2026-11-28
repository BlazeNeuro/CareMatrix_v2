// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/**
 * @title ConsentRegistry
 * @notice On-chain DPDP Act 2023 consent proof ledger storing ONLY hashes
 *         (patientIdHash, hospitalId, purposeHash, expiry). Never stores PII.
 */
contract ConsentRegistry is AccessControl, ReentrancyGuard {
    bytes32 public constant CONSENT_RECORDER_ROLE = keccak256("CONSENT_RECORDER_ROLE");

    struct ConsentRecord {
        bool exists;
        bytes32 patientIdHash;
        bytes32 hospitalId;
        bytes32 purposeHash;
        uint256 grantedAt;
        uint256 expiresAt;
        bool revoked;
        uint256 revokedAt;
    }

    mapping(bytes32 => ConsentRecord) private _consents;

    event ConsentGranted(
        bytes32 indexed consentId,
        bytes32 indexed patientIdHash,
        bytes32 indexed hospitalId,
        bytes32 purposeHash,
        uint256 expiresAt,
        uint256 timestamp
    );

    event ConsentRevoked(
        bytes32 indexed consentId,
        bytes32 indexed patientIdHash,
        bytes32 indexed hospitalId,
        uint256 timestamp
    );

    constructor(address admin, address recorder) {
        require(admin != address(0), "Invalid admin");
        require(recorder != address(0), "Invalid recorder");
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(CONSENT_RECORDER_ROLE, recorder);
    }

    function grantConsent(
        bytes32 consentId,
        bytes32 patientIdHash,
        bytes32 hospitalId,
        bytes32 purposeHash,
        uint256 expiresAt
    ) external onlyRole(CONSENT_RECORDER_ROLE) nonReentrant {
        require(consentId != bytes32(0), "Empty consentId");
        require(patientIdHash != bytes32(0), "Empty patientIdHash");
        require(hospitalId != bytes32(0), "Empty hospitalId");
        require(purposeHash != bytes32(0), "Empty purposeHash");
        require(expiresAt > block.timestamp, "Expiry must be in future");
        require(!_consents[consentId].exists, "Consent already recorded");

        _consents[consentId] = ConsentRecord({
            exists: true,
            patientIdHash: patientIdHash,
            hospitalId: hospitalId,
            purposeHash: purposeHash,
            grantedAt: block.timestamp,
            expiresAt: expiresAt,
            revoked: false,
            revokedAt: 0
        });

        emit ConsentGranted(
            consentId,
            patientIdHash,
            hospitalId,
            purposeHash,
            expiresAt,
            block.timestamp
        );
    }

    function revokeConsent(
        bytes32 consentId
    ) external onlyRole(CONSENT_RECORDER_ROLE) nonReentrant {
        ConsentRecord storage rec = _consents[consentId];
        require(rec.exists, "Consent does not exist");
        require(!rec.revoked, "Consent already revoked");

        rec.revoked = true;
        rec.revokedAt = block.timestamp;

        emit ConsentRevoked(
            consentId,
            rec.patientIdHash,
            rec.hospitalId,
            block.timestamp
        );
    }

    function isConsentActive(bytes32 consentId) external view returns (bool) {
        ConsentRecord memory rec = _consents[consentId];
        return rec.exists && !rec.revoked && block.timestamp < rec.expiresAt;
    }

    function getConsent(
        bytes32 consentId
    )
        external
        view
        returns (
            bool exists,
            bytes32 patientIdHash,
            bytes32 hospitalId,
            bytes32 purposeHash,
            uint256 grantedAt,
            uint256 expiresAt,
            bool revoked,
            uint256 revokedAt
        )
    {
        ConsentRecord memory rec = _consents[consentId];
        return (
            rec.exists,
            rec.patientIdHash,
            rec.hospitalId,
            rec.purposeHash,
            rec.grantedAt,
            rec.expiresAt,
            rec.revoked,
            rec.revokedAt
        );
    }
}
