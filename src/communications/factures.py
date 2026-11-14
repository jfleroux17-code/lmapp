"""Envoi d'une facture au client (PRD C4) : par courriel, PDF joint; par texto, avec le lien public de la facture (L1)."""
from django.core.exceptions import ValidationError
from django.utils import formats

from communications import envoi, segments
from communications.models import Genre, Message
from facturation.models import Facture
from facturation.templatetags.argent import argent


def _texte(f):
    ent = f.entreprise
    if f.genre == Facture.Genre.SOLDE_OUVERTURE:
        corps = f"Voici le solde de votre compte{f' (saison {f.saison_origine})' if f.saison_origine else ''} : {argent(f.solde)}."
    else:
        corps = f"Voici votre facture n° {f.numero} du {formats.date_format(f.date_facture, 'j F Y')}, au montant de {argent(f.total)}."
        if f.solde != f.total:
            corps += f" Solde à payer : {argent(f.solde)}."
    ech = f.echeancier()
    if ech and f.solde > 0:
        # Facture de la saison : l'échéancier (décision de JF, 12 novembre 2026)
        corps += "\nVersements :" + "".join(
            f"\n- {v.rang}{'er' if v.rang == 1 else 'e'} versement ({v.pourcentage} %) : {argent(m)} le {formats.date_format(v.date_prevue, 'j F Y')}"
            + (" (payé)" if paye else "") for v, m, paye in ech)
    elif f.date_echeance and f.solde > 0:
        corps += f"\nÀ payer au plus tard le {formats.date_format(f.date_echeance, 'j F Y')}."
    lignes = [f"Bonjour {f.client.nom_affiche},", corps]
    if f.solde > 0 and ent.interac_courriel:
        reference = f", en indiquant le numéro de facture {f.numero}" if f.numero else ""
        lignes.append(f"Paiement par virement Interac à {ent.interac_courriel}{reference}.")
    lignes.append("Merci!")
    lignes.append(ent.signature_messages or ent.nom)
    return "\n\n".join(lignes)


def _texto(f):
    """Court (201 caractères au plus) : le montant, l'échéance et le lien vers la page de la facture (le PDF s'y
    télécharge). Si le nom ou la signature est long, on enlève d'abord la formule, puis l'échéance."""
    ent = f.entreprise
    if f.genre == Facture.Genre.SOLDE_OUVERTURE:
        quoi = f"le solde de votre compte : {argent(f.solde)}"
    else:
        quoi = f"votre facture n° {f.numero} : {argent(f.total)}"
        if f.solde != f.total:
            quoi += f", solde à payer {argent(f.solde)}"
    prochain = next(((v, m) for v, m, paye in f.echeancier() if not paye), None)
    if prochain and f.solde > 0:  # facture de la saison : le prochain versement à payer
        v, m = prochain
        echeance = f", {v.rang}{'er' if v.rang == 1 else 'e'} versement ({v.pourcentage} %) {argent(m)} d'ici le {formats.date_format(v.date_prevue, 'j F')}"
    else:
        echeance = f", à payer d'ici le {formats.date_format(f.date_echeance, 'j F')}" if f.date_echeance and f.solde > 0 else ""
    lien, signature = f.lien_public(), ent.signature_messages or ent.nom
    Quoi = quoi[:1].upper() + quoi[1:]
    return segments.premier_qui_entre(
        f"Bonjour {f.client.nom_affiche}, voici {quoi}{echeance}. Pour la voir : {lien}\n{signature}",
        f"Bonjour {f.client.nom_affiche}, {quoi}{echeance}. {lien}\n{signature}",
        f"{Quoi}{echeance}. {lien}\n{signature}",
        f"{Quoi}. {lien}\n{signature}",
    )


def sujet(f):
    if f.genre == Facture.Genre.SOLDE_OUVERTURE:
        return f"Solde de votre compte : {f.entreprise.nom}"
    return f"Facture n° {f.numero} : {f.entreprise.nom}"


def envoyer_facture(f, canal=Message.Canal.COURRIEL):
    """Crée le message et le confie à l'envoi. La facture doit être émise, et le client avoir un courriel
    (PDF joint) ou un cellulaire (lien vers la facture)."""
    if f.statut != Facture.Statut.EMISE:
        raise ValidationError("Seule une facture émise peut être envoyée.")
    if canal == Message.Canal.TEXTO:
        if not f.client.cellulaire:
            raise ValidationError("Ce client n'a pas de cellulaire.")
        m = Message.objects.create(entreprise=f.entreprise, client=f.client, genre=Genre.FACTURE, canal=canal,
                                   destinataire=f.client.cellulaire, contenu=_texto(f), facture=f)
        return envoi.envoyer(m)
    if not f.client.courriel:
        raise ValidationError("Ce client n'a pas d'adresse courriel.")
    m = Message.objects.create(entreprise=f.entreprise, client=f.client, genre=Genre.FACTURE, canal=Message.Canal.COURRIEL,
                               destinataire=f.client.courriel, sujet=sujet(f), contenu=_texte(f), facture=f)
    return envoi.envoyer(m)
