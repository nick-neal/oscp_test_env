<?php
require __DIR__ . '/includes/config.php';
$db = portal_db();
$id = isset($_GET['id']) ? $_GET['id'] : '1';
$result = $db->query("SELECT name, description, price FROM products WHERE id = " . $id);
?>
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Product details - Quarry Logistics</title>
  <link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<header>
  <h1>Customer Portal</h1>
  <nav><a href="/">Catalogue</a></nav>
</header>
<main>
<?php if ($result === false): ?>
  <p class="error">Database error: <?= htmlspecialchars($db->error) ?></p>
<?php elseif ($result->num_rows === 0): ?>
  <p>No such product.</p>
<?php else: ?>
  <?php while ($r = $result->fetch_assoc()): ?>
  <article>
    <h2><?= htmlspecialchars((string) $r['name']) ?></h2>
    <p><?= htmlspecialchars((string) $r['description']) ?></p>
    <p class="price">$<?= htmlspecialchars((string) $r['price']) ?> per tonne</p>
  </article>
  <?php endwhile; ?>
<?php endif; ?>
</main>
<footer>Quarry Logistics customer portal &middot; v2.3.1</footer>
</body>
</html>
